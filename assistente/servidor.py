"""Webhook do WhatsApp (API oficial da Meta). Rodar: uvicorn assistente.servidor:app --port 8001
A Meta precisa de um endereco publico https apontando pra /webhook."""
import hashlib
import hmac
import json
import logging
import os
from datetime import datetime

import httpx
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response

from assistente import audio, avisos, db, mensageria, site, visao
from assistente.agente import CotaEsgotada
from assistente.config import autorizados, env, normalizar_telefone
from assistente.limite import LimitePorTelefone

log = logging.getLogger("assistente")
# docs/openapi desligados: nao entrega o mapa das rotas pra quem achar o endereco
app = FastAPI(title="Assistente financeiro", docs_url=None, redoc_url=None, openapi_url=None)
limite = LimitePorTelefone()
# teto por dia (protege o credito da IA se o celular de alguem da lista for clonado ou entrar em loop)
limite_dia = LimitePorTelefone(maximo=int(os.getenv("LIMITE_DIA", "200")), janela_s=86400)
limite_global = LimitePorTelefone(maximo=int(os.getenv("LIMITE_GLOBAL_DIA", "500")), janela_s=86400)
MAX_CORPO = 256 * 1024  # webhook da Meta tem poucos KB; mais que isso e abuso
GRAPH = "https://graph.facebook.com/v21.0"
SO_TEXTO = "Por enquanto eu só entendo texto, áudio e foto. Pode me escrever, mandar um áudio ou uma foto?"
ERRO = "Tive um probleminha aqui. Pode mandar de novo?"
OCUPADO = "Estou com muito movimento agora. Tenta de novo daqui a alguns minutinhos?"
ERRO_AUDIO = "Não consegui ouvir esse áudio direito. Pode mandar de novo ou escrever?"
LIMITE_AVISO = "Recebi muitas mensagens em pouco tempo. Me chama de novo daqui a alguns minutinhos, tá?"
PREFIXO_AUDIO = "[áudio transcrito] "
PREFIXO_FOTO = "[foto recebida] "
ERRO_FOTO = "Não consegui ler essa foto. Tenta mandar de novo, bem de frente e com luz, ou me escreve o valor?"


def assinatura_valida(corpo: bytes, cabecalho: str | None, segredo: str) -> bool:
    """Confere o X-Hub-Signature-256 da Meta (HMAC-SHA256 do corpo com o App Secret)."""
    if not cabecalho or not cabecalho.startswith("sha256="):
        return False
    esperado = hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado.encode(), cabecalho[7:].encode())


def extrair_mensagens(payload: dict) -> list[dict]:
    """Achata o JSON da Meta em [{phone_number_id, telefone, wamid, tipo, texto, midia_id}]. Ignora status de entrega."""
    saida = []
    def lista(x):
        return [i for i in x if isinstance(i, dict)] if isinstance(x, list) else []

    def obj(x):
        return x if isinstance(x, dict) else {}

    def txt(x):
        return x if isinstance(x, str) else None

    for entrada in lista(obj(payload).get("entry")):
        for mudanca in lista(entrada.get("changes")):
            valor = obj(mudanca.get("value"))
            pid = obj(valor.get("metadata")).get("phone_number_id")
            for m in lista(valor.get("messages")):
                saida.append({
                    "phone_number_id": pid, "telefone": txt(m.get("from")), "wamid": txt(m.get("id")), "tipo": txt(m.get("type")),
                    "texto": txt(obj(m.get("text")).get("body")),
                    "midia_id": txt(obj(m.get("audio")).get("id")) or txt(obj(m.get("image")).get("id")),
                    "legenda": txt(obj(m.get("image")).get("caption")),
                    "subtipo": txt(obj(m.get("unsupported")).get("type")),
                })
    return saida


def registrar_status(payload: dict) -> None:
    """Loga avisos de entrega da Meta. Envio 'aceito' (200) pode falhar depois; o motivo so vem aqui."""
    try:
        for entrada in payload.get("entry") or []:
            for mudanca in entrada.get("changes") or []:
                for st in (mudanca.get("value") or {}).get("statuses") or []:
                    final = str(st.get("recipient_id", ""))[-4:]
                    if st.get("status") == "failed":
                        log.error("Meta NAO entregou (final %s): %s", final, json.dumps(st.get("errors"), ensure_ascii=False)[:400])
    except (AttributeError, TypeError):
        pass


def enviar_texto(phone_number_id: str, para: str, texto: str) -> None:
    r = httpx.post(
        f"{GRAPH}/{phone_number_id}/messages",
        headers={"Authorization": f"Bearer {env('WHATSAPP_TOKEN')}"},
        json={"messaging_product": "whatsapp", "to": para, "type": "text", "text": {"body": texto}},
        timeout=20,
    )
    if r.status_code >= 400:
        log.error("Meta recusou o envio (%s): %s", r.status_code, r.text[:300])
    r.raise_for_status()


def texto_da_foto(chave: str, msg: dict) -> str:
    """Foto vira texto pro agente: doce da dona -> foto pendente do site; nota/comprovante -> dados lidos.
    A mesma nota/comprovante mandado de novo vem com aviso, pra nao anotar duas vezes."""
    usuario = db.garantir_usuario(chave)
    conteudo, mime = audio.baixar_imagem(msg["midia_id"])
    dados = visao.ler_imagem(conteudo, mime)
    legenda = (msg.get("legenda") or "").strip()[:300]
    if dados.get("tipo") == "foto_produto" and site.dona() == chave:
        site.guardar_foto(usuario["id"], conteudo, mime)
        return PREFIXO_FOTO + (legenda or "(sem legenda: pergunte de qual doce e)")
    texto = visao.descrever(dados, legenda)
    if dados.get("tipo") in ("nota_compra", "comprovante_pagamento"):
        quando = db.imagem_ja_vista(usuario["id"], hashlib.sha256(conteudo).hexdigest())
        if quando:
            try:
                dia = datetime.fromisoformat(quando.replace("Z", "+00:00")).strftime("%d/%m")
            except ValueError:
                dia = "antes"
            texto += f"\nATENÇÃO: essa mesma imagem já foi mandada em {dia}. Pergunte antes de anotar de novo."
    return texto[:2500]


def tratar_mensagem(msg: dict) -> None:
    """Roda em segundo plano: a Meta exige resposta rapida (200) ao webhook."""
    try:
        if not (msg["wamid"] and msg["telefone"] and msg["phone_number_id"]):
            return
        if msg["tipo"] == "unsupported" and msg.get("subtipo") == "album":
            return  # fotos mandadas juntas: a Meta so avisa o album (sem conteudo); cada foto chega separada e e lida
        pid = str(msg["phone_number_id"])
        # o id vai na URL da resposta: so digitos; e, se configurado, so o numero do assistente
        fixo = os.getenv("WHATSAPP_PHONE_NUMBER_ID")
        if not pid.isdigit() or (fixo and pid != fixo):
            log.warning("phone_number_id inesperado: ignorado")
            return
        chave = normalizar_telefone(msg["telefone"])
        if chave not in autorizados():
            log.warning("numero nao autorizado (final %s): ignorado", chave[-4:])
            return
        if not db.marcar_mensagem_processada(msg["wamid"]):
            return  # reenvio da Meta: ja tratamos
        decisao = limite.checar(chave)
        if decisao == "ok":
            decisao = limite_dia.checar(chave)
        if decisao == "ok" and limite_global.checar("todos") != "ok":
            log.error("teto global do dia atingido: mensagem ignorada")
            decisao = "ignorar"
    except Exception:
        log.exception("falha ao preparar mensagem")
        return
    if decisao == "ignorar":
        return
    try:
        if decisao == "avisar":
            resposta = LIMITE_AVISO
        elif msg["tipo"] == "audio" and msg["midia_id"]:
            texto = audio.audio_para_texto(msg["midia_id"])
            resposta = mensageria.processar(chave, PREFIXO_AUDIO + texto[:1500]) if texto else ERRO_AUDIO
        elif msg["tipo"] == "image" and msg["midia_id"]:
            resposta = mensageria.processar(chave, texto_da_foto(chave, msg))
        elif msg["tipo"] != "text" or not msg["texto"]:
            resposta = SO_TEXTO
        else:
            resposta = mensageria.processar(chave, msg["texto"][:1500])
    except CotaEsgotada:
        log.error("IA sem cota agora (todos os modelos do Groq)")
        resposta = OCUPADO
    except Exception:
        log.exception("falha no assistente")
        resposta = ERRO_AUDIO if msg["tipo"] == "audio" else ERRO_FOTO if msg["tipo"] == "image" else ERRO
    try:
        # responde no formato com o 9 (55 + DDD + 9 + numero): a Meta entrega celular BR sem o 9, mas a lista de
        # destinatarios do numero de teste (e o cadastro em geral) usa com o 9, e sem ele o envio da erro 400
        enviar_texto(msg["phone_number_id"], normalizar_telefone(msg["telefone"]), resposta)
    except Exception:
        log.exception("falha ao enviar resposta pelo WhatsApp")


@app.get("/saude")
def saude():
    return {"ok": True}


@app.get("/webhook")
def verificar(request: Request):
    """Verificacao inicial da Meta ao cadastrar o webhook."""
    p = request.query_params
    esperado = os.getenv("WHATSAPP_VERIFY_TOKEN") or ""
    if len(esperado) < 16:
        log.error("WHATSAPP_VERIFY_TOKEN curto demais (minimo 16 caracteres): verificacao recusada")
        raise HTTPException(403, "token invalido")
    if (p.get("hub.mode") == "subscribe"
            and hmac.compare_digest(p.get("hub.verify_token", "").encode(), esperado.encode())):
        return Response(p.get("hub.challenge", ""), media_type="text/plain")
    raise HTTPException(403, "token invalido")


@app.on_event("startup")
def _ligar_avisos() -> None:
    def enviar(tel: str, texto: str) -> None:
        enviar_texto(env("WHATSAPP_PHONE_NUMBER_ID"), normalizar_telefone(tel), texto)
    avisos.iniciar(enviar)


@app.post("/webhook")
async def receber(request: Request, tarefas: BackgroundTasks):
    segredo = os.getenv("META_APP_SECRET")
    if not segredo:
        raise HTTPException(503, "META_APP_SECRET nao configurado")
    tamanho = request.headers.get("content-length") or "0"
    if not tamanho.isdigit() or int(tamanho) > MAX_CORPO:
        raise HTTPException(413, "corpo grande demais")
    corpo = b""
    async for pedaco in request.stream():  # le aos poucos e corta se passar do limite (mesmo sem content-length)
        corpo += pedaco
        if len(corpo) > MAX_CORPO:
            raise HTTPException(413, "corpo grande demais")
    if not assinatura_valida(corpo, request.headers.get("X-Hub-Signature-256"), segredo):
        raise HTTPException(403, "assinatura invalida")
    try:
        payload = json.loads(corpo)
    except (ValueError, RecursionError):  # JSON quebrado, byte invalido (UnicodeDecodeError) ou aninhado demais
        raise HTTPException(400, "json invalido")
    if not isinstance(payload, dict):
        raise HTTPException(400, "json invalido")
    registrar_status(payload)
    for msg in extrair_mensagens(payload):
        tarefas.add_task(tratar_mensagem, msg)
    return {"ok": True}

# Nao existe rota /simular: por tras de um tunel (ngrok/cloudflared) todo pedido chega como 127.0.0.1, entao a
# checagem "so local" deixava qualquer pessoa da internet usar o assistente com qualquer numero. Pra testar no
# computador use o chat.bat, que nem passa pela internet.
