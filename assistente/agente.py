"""Agente: Claude Haiku (principal) com Groq de reserva. Mesmas ferramentas, mesmo historico.

O historico e guardado num formato neutro (o do Groq/OpenAI) e convertido na hora pro formato da Anthropic,
entao da pra trocar de IA no meio da conversa sem perder nada."""
import json
import logging
import os
import re
import threading
import time
from typing import NamedTuple

import groq

from assistente.config import env
from assistente.ferramentas import SCHEMAS, Contexto, executar
from assistente.prompt import montar_prompt, partes_do_prompt

log = logging.getLogger("assistente")

MODELO_CLAUDE_PADRAO = "claude-haiku-5-5"
# Modelos do Groq (reserva). Nao herda o GROQ_MODEL do agendamento (gpt-oss), que vazava o proprio raciocinio.
# (o llama-3.3-70b-versatile saiu do ar no Groq: devolve 404, visto no teste de 26/11/2026)
MODELOS = list(dict.fromkeys(m for m in (os.getenv("ASSISTENTE_GROQ_MODEL"), "openai/gpt-oss-120b",
                                          "openai/gpt-oss-20b") if m))
# US$ por milhao de tokens (entrada, saida), das paginas de preco da Anthropic e do Groq. So pra estimar.
PRECOS = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.0, 10.0),
          "openai/gpt-oss-120b": (0.15, 0.60), "openai/gpt-oss-20b": (0.075, 0.30),
          "llama-3.3-70b-versatile": (0.59, 0.79)}
_ate: dict[str, float] = {}  # provedor/modelo -> ate quando esta fora (sem cota, sem credito, fora do ar)
MAX_VOLTAS = 8
MAX_FERRAMENTAS_POR_MSG = 25  # uma mensagem com 50 itens nao vira 50 gravacoes de uma vez
MAX_TEXTO_RUIM = 3
MAX_VOLTAS_COM_ERRO = 3  # voltas seguidas em que TODA ferramenta deu erro: a IA nao vai acertar na quarta
NAO_CONSEGUI = ("Não consegui fazer essa conta aqui. Me manda de novo com os números principais "
                "(ingredientes, preço do pacote e quanto rende) que eu tento outra vez?")
ESPERAS = [2, 5, 10]
FALLBACK = "Desculpa, me enrolei aqui. Pode me falar de novo o que você precisa?"
TOOLS_GROQ = [{"type": "function", "function": {"name": s["name"], "description": s["description"],
                                                "parameters": s["input_schema"]}} for s in SCHEMAS]
_clientes: dict = {}
_tl = threading.local()  # uso de tokens da mensagem em andamento (cada conversa roda numa thread)


class Chamada(NamedTuple):
    id: str
    nome: str
    args: str  # JSON


class Resposta(NamedTuple):
    texto: str
    chamadas: list


class CotaEsgotada(RuntimeError):
    """Nenhuma IA disponivel agora (sem cota, sem credito ou fora do ar)."""


# ---------- escolha do provedor e medicao de uso ----------

def provedor() -> str:
    """PROVEDOR_IA=claude|groq. Sem isso: claude se houver ANTHROPIC_API_KEY, senao groq."""
    p = os.getenv("PROVEDOR_IA", "").strip().lower()
    if p in ("claude", "groq"):
        return p
    return "claude" if os.getenv("ANTHROPIC_API_KEY") else "groq"


def custo_usd(modelo: str, entrada: int, saida: int, cache_lido: int = 0, cache_gravado: int = 0) -> float:
    """entrada = tokens fora do cache. Cache lido custa 10% e gravar custa 125% do preco de entrada (Anthropic)."""
    pin, pout = PRECOS.get(modelo, (0.0, 0.0))
    return (entrada * pin + cache_lido * pin * 0.1 + cache_gravado * pin * 1.25 + saida * pout) / 1_000_000


def _registrar_uso(modelo: str, entrada: int, saida: int, cache_lido: int = 0, cache_gravado: int = 0) -> None:
    u = getattr(_tl, "uso", None) or {"modelo": modelo, "entrada": 0, "saida": 0, "cache_lido": 0,
                                      "cache_gravado": 0, "chamadas": 0}
    u["modelo"] = modelo
    u["entrada"] += entrada or 0
    u["saida"] += saida or 0
    u["cache_lido"] += cache_lido or 0
    u["cache_gravado"] += cache_gravado or 0
    u["chamadas"] += 1
    _tl.uso = u


def ultimo_uso() -> dict:
    """Modelo e tokens gastos na ultima mensagem respondida nesta thread."""
    return dict(getattr(_tl, "uso", None) or {"modelo": None, "entrada": 0, "saida": 0, "cache_lido": 0,
                                               "cache_gravado": 0, "chamadas": 0})


def modelo_atual() -> str | None:
    """Primeiro modelo do Groq que nao esta bloqueado agora."""
    agora = time.time()
    return next((m for m in MODELOS if _ate.get(m, 0) <= agora), None)


# ---------- Claude ----------

def _claude():
    if "claude" not in _clientes:
        import anthropic  # so carrega se for usar (da pra rodar so com Groq sem instalar)
        _clientes["claude"] = anthropic.Anthropic(api_key=env("ANTHROPIC_API_KEY"), timeout=30, max_retries=2)
    return _clientes["claude"]


def _id(texto: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "_", texto or "")


def para_anthropic(historico: list) -> list:
    """Historico neutro (user/assistant/tool no estilo OpenAI) -> mensagens da API da Anthropic."""
    saida: list = []

    def juntar(papel: str, blocos: list) -> None:
        if saida and saida[-1]["role"] == papel:  # a API exige papeis alternados
            saida[-1]["content"] = saida[-1]["content"] + blocos
        else:
            saida.append({"role": papel, "content": blocos})

    for e in historico:
        papel = e.get("role")
        if papel == "user" and (e.get("content") or "").strip():
            juntar("user", [{"type": "text", "text": e["content"]}])
        elif papel == "assistant":
            blocos = []
            if (e.get("content") or "").strip():
                blocos.append({"type": "text", "text": e["content"]})
            for tc in e.get("tool_calls") or []:
                try:
                    entrada = json.loads(tc["function"].get("arguments") or "{}")
                except json.JSONDecodeError:
                    entrada = {}
                blocos.append({"type": "tool_use", "id": _id(tc["id"]), "name": tc["function"]["name"],
                               "input": entrada if isinstance(entrada, dict) else {}})
            if blocos:
                juntar("assistant", blocos)
        elif papel == "tool":
            juntar("user", [{"type": "tool_result", "tool_use_id": _id(e["tool_call_id"]),
                             "content": e["content"]}])
    return saida


TOOLS_CLAUDE = [dict(s) for s in SCHEMAS]
TOOLS_CLAUDE[-1] = {**TOOLS_CLAUDE[-1], "cache_control": {"type": "ephemeral"}}


def mensagens_com_cache(mensagens: list) -> list:
    """Marca o fim do historico pra cache: na 2a volta (depois da ferramenta) e na proxima mensagem
    (se vier em ate 5 min) o comeco ja lido sai a 10% do preco."""
    if not mensagens:
        return mensagens
    ultima = mensagens[-1]
    blocos = [dict(b) for b in ultima["content"]]
    blocos[-1]["cache_control"] = {"type": "ephemeral"}
    return mensagens[:-1] + [{**ultima, "content": blocos}]


# Ficha tecnica com ~10 ingredientes passa de 1800 tokens de saida. Com 1024 a resposta era cortada no meio da
# ferramenta, chegava como {} e o agente entrava em loop ("me enrolei"). Cortou? Tenta uma vez com mais espaco.
MAX_TOKENS = (4096, 8192)
PEDIR_EM_PARTES = ("Essa conta ficou grande demais pra eu fazer de uma vez só. "
                   "Me manda em duas partes? Primeiro metade dos ingredientes, depois o resto.")


def _chamar_claude(sistema: str | list, historico: list, temperatura: float) -> Resposta:
    modelo = os.getenv("ANTHROPIC_MODEL", MODELO_CLAUDE_PADRAO)
    mensagens = mensagens_com_cache(para_anthropic(historico))
    for limite in MAX_TOKENS:
        r = _claude().messages.create(
            model=modelo, max_tokens=limite, system=sistema, tools=TOOLS_CLAUDE,  # (SDK 2.x nao aceita temperature)
            messages=mensagens)
        u = r.usage
        lidos = getattr(u, "cache_read_input_tokens", 0) or 0
        gravados = getattr(u, "cache_creation_input_tokens", 0) or 0
        _registrar_uso(modelo, u.input_tokens, u.output_tokens, lidos, gravados)
        if getattr(r, "stop_reason", None) != "max_tokens":
            break
        log.warning("resposta do Claude cortada em %s tokens", limite)
    texto = "".join(b.text for b in r.content if b.type == "text")
    if getattr(r, "stop_reason", None) == "max_tokens":
        return Resposta(PEDIR_EM_PARTES, [])  # ferramenta pela metade nunca roda
    chamadas = [Chamada(_id(b.id), b.name, json.dumps(b.input, ensure_ascii=False))
                for b in r.content if b.type == "tool_use"]
    return Resposta(texto, chamadas)


# ---------- Groq (reserva) ----------

def _extras(modelo: str) -> dict:
    """gpt-oss pensa antes de responder: pedimos pro Groq nao devolver esse rascunho."""
    if "gpt-oss" in modelo:
        return {"extra_body": {"include_reasoning": False}}
    return {}


def _groq() -> groq.Groq:
    if "groq" not in _clientes:
        _clientes["groq"] = groq.Groq(api_key=env("GROQ_API_KEY"), timeout=30)
    return _clientes["groq"]


def _temporario(e: Exception) -> bool:
    if isinstance(e, groq.APIConnectionError):
        return True
    if isinstance(e, groq.APIStatusError):
        return e.status_code in (413, 429, 500, 502, 503) or (e.status_code == 400 and ("tool_use_failed" in str(e) or "output_parse_failed" in str(e)))
    return False


def _modelo_indisponivel(e: Exception) -> bool:
    return isinstance(e, groq.APIStatusError) and (
        e.status_code == 404 or "decommissioned" in str(e) or "model_not_found" in str(e))


def _cota_diaria(e: Exception) -> bool:
    """429 por limite do DIA (tokens ou pedidos por dia): esperar uns segundos nao adianta, troca de modelo."""
    t = str(e)
    return isinstance(e, groq.APIStatusError) and e.status_code == 429 and (
        "per day" in t or "(TPD)" in t or "(RPD)" in t)


# ---------- modo economico do Groq: so as ferramentas que combinam com a conversa ----------
# O plano gratis do Groq aceita ~8 mil tokens por minuto. Com as 20 ferramentas o pedido passa disso, entao no Groq
# vai sempre o basico + os grupos que a mensagem (ou a conversa recente) pede. No Claude vai tudo (sai barato com cache).

NUCLEO = {"registrar_lancamento", "registrar_venda", "listar_lancamentos", "corrigir_lancamento", "apagar_lancamento", "resumo", "configurar"}
GRUPOS = {
    "site": (re.compile(r"\bsite\b|foto|card[aá]pio|vitrine|\[foto recebida", re.I),
             {"mostrar_no_site", "ver_site", "foto_do_produto", "salvar_produto"}),
    "encomendas": (re.compile(r"\[foto lida|encomend|sinal|fiad|dev[eio]|pag[oau]|receb|entreg|client|falt|restant|cancel|amanh", re.I),
                   {"registrar_encomenda", "listar_encomendas", "receber_encomenda", "cancelar_encomenda"}),
    "contas": (re.compile(r"conta|aluguel|luz|energia|[aá]gua|internet|boleto|venc|\bdas\b|fix[ao]|parcela", re.I),
               {"cadastrar_conta", "contas_do_mes", "pagar_conta", "remover_conta"}),
    "precos": (re.compile(r"nota/cupom|pre[cç]o|cust|margem|lucr|receita|ingredi|rend|produt|cobr|ficha|subiu|aument|\bkg\b|\d\s?g\b|"
                          r"\bml\b|lata|pacote|caixa de|unidade|ifood|tabela|card[aá]pio", re.I),
               {"salvar_produto", "salvar_precos", "listar_produtos", "lucro_dos_produtos", "sugerir_preco", "custo_unitario", "custo_receita", "atualizar_ingrediente"}),
    "lista": (re.compile(r"\blista\b|mercado|comprar|compra[sr]?\b|comprei|acab(ou|aram)|anot[ae]|faltando|risca|supermercado|atacad", re.I),
              {"adicionar_na_lista", "ver_lista", "tirar_da_lista", "limpar_lista"}),
}


def ferramentas_para(historico: list) -> set[str]:
    """Nucleo + grupos citados na ultima mensagem dela ou usados nas ultimas voltas da conversa."""
    nomes = set(NUCLEO)
    ultima = next((e.get("content") or "" for e in reversed(historico) if e.get("role") == "user"), "")
    usadas = {tc["function"]["name"] for e in historico[-12:] for tc in (e.get("tool_calls") or [])}
    for regex, grupo in GRUPOS.values():
        if regex.search(ultima) or usadas & grupo:
            nomes |= grupo
    return nomes


def _tools_groq(historico: list) -> list:
    if os.getenv("GROQ_TODAS_FERRAMENTAS") == "1":
        return TOOLS_GROQ
    nomes = ferramentas_para(historico)
    return [t for t in TOOLS_GROQ if t["function"]["name"] in nomes]


def _chamar_groq(sistema: str, historico: list, temperatura: float) -> Resposta:
    espera = 0
    tools = _tools_groq(historico)
    while True:
        modelo = modelo_atual()
        if modelo is None:
            raise CotaEsgotada("sem cota nos modelos do Groq agora")
        try:
            r = _groq().chat.completions.create(
                model=modelo, messages=[{"role": "system", "content": sistema}] + historico, tools=tools,
                tool_choice="auto", temperature=temperatura, max_tokens=MAX_TOKENS[0], **_extras(modelo))
        except (groq.APIStatusError, groq.APIConnectionError) as e:
            if _modelo_indisponivel(e):
                _ate[modelo] = time.time() + 86400  # saiu do ar: nem tenta de novo hoje
                continue
            if _cota_diaria(e):
                _ate[modelo] = time.time() + 900  # cota do dia acabou: usa outro e volta a tentar em 15 min
                continue
            if not _temporario(e) or espera >= len(ESPERAS):
                raise
            time.sleep(ESPERAS[espera])
            espera += 1
            continue
        m = r.choices[0].message
        uso = getattr(r, "usage", None)
        _registrar_uso(modelo, getattr(uso, "prompt_tokens", 0), getattr(uso, "completion_tokens", 0))
        return Resposta(m.content or "", [Chamada(tc.id, tc.function.name, tc.function.arguments or "{}")
                                          for tc in (m.tool_calls or [])])


# ---------- laco principal ----------

def _chamar(sistema: str | tuple, historico: list, temperatura: float = 0.2) -> Resposta:
    """Claude primeiro; se falhar (sem credito, fora do ar...), usa o Groq e deixa o Claude de molho por 2 min.
    sistema pode vir como (parte_fixa, parte_do_dia): a fixa vai pro cache do Claude."""
    if isinstance(sistema, tuple):
        fixo, dia = sistema
        blocos = [{"type": "text", "text": fixo, "cache_control": {"type": "ephemeral"}}, {"type": "text", "text": dia}]
        texto_corrido = fixo + "\n\n" + dia
    else:
        blocos = texto_corrido = sistema
    if provedor() == "claude" and _ate.get("claude", 0) <= time.time():
        try:
            return _chamar_claude(blocos, historico, temperatura)
        except Exception as e:
            if not os.getenv("GROQ_API_KEY"):
                raise
            log.warning("Claude falhou (%s: %s); usando o Groq", type(e).__name__, str(e)[:200])
            _ate["claude"] = time.time() + 120
    return _chamar_groq(texto_corrido, historico, temperatura)


_INVISIVEIS = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")


def limpar_formatacao(texto: str) -> str:
    """Ajusta pro WhatsApp: tira caracteres invisiveis, **negrito** vira *negrito* e tira cabecalhos markdown (#)."""
    texto = _INVISIVEIS.sub("", texto or "")
    texto = re.sub(r"\*\*(.+?)\*\*", r"*\1*", texto, flags=re.S)
    texto = re.sub(r"(?m)^\s*#{1,6}\s*", "", texto)
    return texto.strip()


_VAZADO = re.compile(r"\b(we need|let's|let us|i need to|the user|respond with|format:)\b", re.I)


def resposta_valida(texto: str) -> bool:
    """Barra o que nunca pode chegar na cliente: vazio, raciocinio em ingles vazado, tempestade de reticencias,
    linhas so de tracos e muitas quebras de linha seguidas (os defeitos vistos nos testes com o gpt-oss)."""
    t = (texto or "").strip()
    if not t or _VAZADO.search(t):
        return False
    if len(re.findall(r"\.\.\.|…", t)) >= 3:
        return False
    if re.search(r"\*{2,}|\(\s*\)", _INVISIVEIS.sub("", t)):  # "****", "( )": formatacao desmontada
        return False
    if re.search(r"(.{25,}?)\s*\1", t, re.S):  # mesmo trecho repetido em seguida (visto no teste real)
        return False
    if re.search(r"\s(\.\.\.|…)\s*\S", t):  # reticencias soltas no meio ("2 bol ... (data 23/11)")
        return False
    if re.search(r"\?\s+\?", t) or re.search(r"\*\s+\*|\*[^*\n]*\s\*(?=\s|$)", t):  # "? ?", "*Entrada *"
        return False
    if re.search(r"\n\s*\n\s*\n", t):
        return False
    if re.search(r"(?m)^\s*[—–\-*]{0,3}\s*$\n\s*^\s*[—–\-]{1,3}\s*$", t):
        return False
    return True


_SO_OK = re.compile(r"^\W*(ok|okay|pronto|anotado|feito|certo)?\W*$", re.I)


def resposta_pronta(saidas: list, perguntas: list, texto_final: str) -> str | None:
    """Se TODAS as ferramentas desta mensagem deram certo e trouxeram confirmacao pronta (anotar venda, gasto,
    encomenda, pagar conta...), a resposta e montada aqui com as confirmacoes, e da IA so aproveita a pergunta que
    faltou (se houver). Assim nunca sai confirmacao quebrada nem lancamento esquecido.
    Espera a IA terminar (ela pode anotar um item por volta) antes de montar. RESPOSTA_RAPIDA=0 desliga."""
    if os.getenv("RESPOSTA_RAPIDA", "1") == "0" or not saidas:
        return None
    # consulta de apoio (ex.: listar_lancamentos pra achar o id antes de corrigir) nao tem confirmacao e nao
    # deve impedir a resposta pronta; sem isso o "Corrigido (era ...)" se perdia e valia o texto da IA
    acoes = [s for s in saidas if not (isinstance(s, dict) and "erro" not in s and "ok" not in s and "confirmacao" not in s)]
    if acoes:
        saidas = acoes
    if not all(isinstance(s, dict) and s.get("ok") and s.get("confirmacao") for s in saidas):
        return None
    linhas = [s["confirmacao"] for s in saidas] + list(dict.fromkeys(perguntas))
    so_consulta = all(s.get("somente_leitura") for s in saidas)
    texto = limpar_formatacao(texto_final or "")
    if not so_consulta and texto and not _SO_OK.match(texto) and resposta_valida(texto):
        # da fala da IA so entra o que for pergunta e ainda nao foi feita
        for linha in texto.splitlines():
            linha = linha.strip()
            if "?" in linha and linha not in linhas and not linha.startswith("✅"):
                linhas.append(linha)
    return "\n".join(linhas)


def responder(historico: list, texto: str, ctx: Contexto) -> str:
    """historico = entradas user/assistant/tool desta usuaria. Em erro, desfaz o que acrescentou."""
    tamanho_original = len(historico)
    _tl.uso = None
    try:
        return limpar_formatacao(_responder(historico, texto, ctx))
    except Exception:
        del historico[tamanho_original:]
        raise


def _responder(historico: list, texto: str, ctx: Contexto) -> str:
    historico.append({"role": "user", "content": texto})
    sistema = partes_do_prompt(ctx)
    ruins = 0
    saidas, perguntas = [], []  # tudo que as ferramentas devolveram nesta mensagem (pode levar varias voltas)
    seguidas_com_erro, inicio_erros = 0, None
    for _ in range(MAX_VOLTAS + MAX_TEXTO_RUIM):
        r = _chamar(sistema, historico, temperatura=0.2 + 0.2 * ruins)
        if not r.chamadas:
            pronta = resposta_pronta(saidas, perguntas, r.texto)
            if pronta:
                historico.append({"role": "assistant", "content": pronta})
                return pronta
            conteudo = limpar_formatacao(r.texto)
            if not resposta_valida(conteudo):
                ruins += 1  # nada entra no historico: so tenta de novo
                if ruins >= MAX_TEXTO_RUIM:
                    historico.append({"role": "assistant", "content": FALLBACK})
                    return FALLBACK
                continue
            historico.append({"role": "assistant", "content": conteudo})
            return conteudo
        # com chamada de ferramenta, o texto que vem junto nao vai pra ninguem (nem pro historico)
        historico.append({"role": "assistant", "content": "", "tool_calls": [
            {"id": c.id, "type": "function", "function": {"name": c.nome, "arguments": c.args or "{}"}}
            for c in r.chamadas]})
        volta_saidas = []
        for c in r.chamadas:
            try:
                args = json.loads(c.args or "{}")
            except json.JSONDecodeError:
                args = {}
            if isinstance(args, dict) and str(args.get("falta_perguntar") or "").strip():
                perguntas.append(str(args.pop("falta_perguntar")).strip()[:200])
            if len(saidas) >= MAX_FERRAMENTAS_POR_MSG:
                saida = {"erro": f"muitos itens numa mensagem so (maximo {MAX_FERRAMENTAS_POR_MSG}): "
                                 "anotei os primeiros, peca pra ela mandar o resto em outra mensagem"}
            else:
                saida = executar(c.nome, args, ctx)
            saidas.append(saida)
            volta_saidas.append(saida)
            historico.append({"role": "tool", "tool_call_id": c.id, "content": json.dumps(saida, ensure_ascii=False)})
        if all(isinstance(s, dict) and "erro" in s for s in volta_saidas):
            if not seguidas_com_erro:
                inicio_erros = len(historico) - len(r.chamadas) - 1  # onde comecou a sequencia de tentativas ruins
            seguidas_com_erro += 1
            if seguidas_com_erro >= MAX_VOLTAS_COM_ERRO:
                del historico[inicio_erros:]  # as tentativas falhas nao ficam na memoria, senao empurram a conversa real
                historico.append({"role": "assistant", "content": NAO_CONSEGUI})
                return NAO_CONSEGUI
        else:
            seguidas_com_erro = 0
    historico.append({"role": "assistant", "content": FALLBACK})
    return FALLBACK
