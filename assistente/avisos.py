"""Avisos automaticos pra dona do negocio, sem ela pedir:
- todo dia ~19h: lembrete do que tem amanha (encomenda pra entregar, conta vencendo);
- domingo ~19h: resumo da semana.
O WhatsApp so deixa a empresa mandar mensagem livre ate 24h depois da ultima mensagem dela. Fora disso o aviso fica
pendente e vai junto da proxima resposta (sem template pago da Meta). A chave unica por dia garante: nunca 2 vezes."""
import logging
import os
import threading
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from assistente import db, ferramentas
from assistente.config import FUSO, autorizados
from assistente.dinheiro import reais
from assistente.ferramentas import Contexto

log = logging.getLogger("assistente")
DIAS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
JANELA = timedelta(hours=23, minutes=30)   # margem antes das 24h da Meta
VALIDADE = timedelta(days=3)               # aviso pendente mais velho que isso perde o sentido
_trava = threading.Lock()                  # entrega (loop x resposta) nunca manda o mesmo aviso duas vezes


def hora_de_avisar(agora: datetime) -> bool:
    hora = int(os.getenv("AVISO_HORA", "19"))
    return hora <= agora.astimezone(ZoneInfo(FUSO)).hour < hora + 3


def lembretes(ctx: Contexto, hoje: date) -> str | None:
    amanha = hoje + timedelta(days=1)
    linhas = []
    for e in db.listar_encomendas(ctx.usuario_id, "aberta"):
        if e.get("data_entrega") != amanha.isoformat():
            continue
        falta = e["valor_total_centavos"] - e["recebido_centavos"]
        extra = f", falta receber {reais(falta)}" if falta > 0 else ", já está paga"
        linhas.append(f"- Entregar {e['descricao']} pra {e['cliente']}{extra}")
    # situacao vista "de amanha": o que vence amanha aparece como "vence hoje" (funciona na virada do mes tambem)
    for c in ferramentas._contas_situacao(ctx, amanha)["contas"]:
        if c["situacao"] == "vence hoje":
            linhas.append(f"- Vence a conta {c['nome']} ({c['valor']})")
    if not linhas:
        return None
    return f"📌 *Lembrete pra amanhã ({DIAS[amanha.weekday()]} {amanha:%d/%m})*\n" + "\n".join(linhas)


def semana(ctx: Contexto, domingo: date) -> str | None:
    ini = domingo - timedelta(days=6)
    r = ferramentas.resumo(ctx, data_inicio=ini.isoformat(), data_fim=domingo.isoformat())
    if "erro" in r or not r.get("qtd_lancamentos"):
        return None
    linhas = [f"📊 *Sua semana* ({ini:%d/%m} a {domingo:%d/%m})", f"- Vendas: *{r['entradas']}*",
              f"- Gastos do negócio: {r['saidas']}", f"- Sobrou: *{r['sobrou']}*"]
    if r["retiradas_pessoais"] != reais(0):
        linhas.append(f"- Gastos pessoais (à parte): {r['retiradas_pessoais']}")
    atual = ferramentas._somar(db.listar_movimentos(ctx.usuario_id, ini, domingo))["entradas"]
    antes = ferramentas._somar(db.listar_movimentos(ctx.usuario_id, ini - timedelta(days=7), ini - timedelta(days=1)))["entradas"]
    if antes > 0:
        var = round((atual - antes) / antes * 100)
        if var > 0:
            linhas.append(f"Vendeu {var}% a mais que a semana anterior 🎉")
        elif var < 0:
            linhas.append(f"Vendeu {-var}% a menos que a semana anterior.")
        else:
            linhas.append("Vendeu o mesmo que a semana anterior.")
    if r["saidas_por_categoria"]:
        maior = r["saidas_por_categoria"][0]
        linhas.append(f"Maior gasto: {maior['categoria']} ({maior['total']}).")
    receber = r.get("a_receber_de_encomendas_e_fiado")
    if receber:
        linhas.append(f"A receber de encomendas e fiado: {receber['total']}.")
    return "\n".join(linhas)


def _janela_aberta(usuario: dict, agora: datetime) -> bool:
    ult = usuario.get("ultima_msg_em")
    if not ult:
        return False
    try:
        quando = datetime.fromisoformat(str(ult).replace("Z", "+00:00"))
    except ValueError:
        return False
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=timezone.utc)
    return agora - quando < JANELA


def pendentes(usuario_id: str, agora: datetime) -> tuple[str, list[int]]:
    """Avisos que nao deu pra mandar (fora das 24h): texto pra ir junto da resposta e os ids pra marcar entregues."""
    avs = db.avisos_desde(usuario_id, agora - VALIDADE, so_pendentes=True)
    hoje = agora.astimezone(ZoneInfo(FUSO)).date()
    validos = []
    for a in avs:
        # lembrete "pra amanha" so vale ate o proprio dia: depois disso so marca como entregue, sem mandar
        if a["chave"].startswith("lembrete:"):
            try:
                if date.fromisoformat(a["chave"].split(":", 1)[1]) + timedelta(days=1) < hoje:
                    continue
            except ValueError:
                continue
        validos.append(a)
    return "\n\n".join(a["texto"] for a in validos), [a["id"] for a in avs]


def rodar(agora: datetime, enviar) -> None:
    hoje = agora.astimezone(ZoneInfo(FUSO)).date()
    for tel in sorted(autorizados()):
        try:
            u = db.garantir_usuario(tel)
            if not u or u.get("avisos_ativos") is False:
                continue
            ctx = Contexto(usuario_id=u["id"], telefone=tel, nome=u.get("nome"))
            tarefas = [(f"lembrete:{hoje.isoformat()}", lembretes(ctx, hoje))]
            if hoje.weekday() == 6:
                tarefas.append((f"semana:{hoje.isoformat()}", semana(ctx, hoje)))
            for chave, texto in tarefas:
                if texto:
                    db.registrar_aviso(u["id"], chave, texto)
            if _janela_aberta(u, agora):
                with _trava:
                    texto, ids = pendentes(u["id"], agora)
                    if texto:
                        enviar(tel, texto)
                        db.marcar_avisos_entregues(u["id"], ids)
        except Exception:
            log.exception("falha nos avisos (final %s)", tel[-4:])


def entregar_junto(usuario_id: str, resposta: str) -> str:
    """Chamado ao responder: se tinha aviso esperando a janela abrir, ele vai na frente da resposta."""
    try:
        with _trava:
            texto, ids = pendentes(usuario_id, datetime.now(timezone.utc))
            if not texto:
                return resposta
            db.marcar_avisos_entregues(usuario_id, ids)
        return f"{texto}\n\n{resposta}"
    except Exception:
        log.exception("falha ao juntar avisos pendentes")
        return resposta


def recentes(usuario_id: str) -> list[str]:
    """Avisos ja entregues nas ultimas 24h: vao pro prompt, pra IA entender quando ela responde a um deles."""
    try:
        return [a["texto"] for a in db.avisos_desde(usuario_id, datetime.now(timezone.utc) - timedelta(hours=24))
                if a.get("entregue")]
    except Exception:
        return []


def iniciar(enviar, intervalo_s: int = 300) -> threading.Thread | None:
    """Loop em segundo plano no servidor. AVISOS=0 no .env desliga."""
    if os.getenv("AVISOS", "1") == "0":
        return None

    def laco():
        while True:
            try:
                agora = datetime.now(timezone.utc)
                if hora_de_avisar(agora):
                    rodar(agora, enviar)
            except Exception:
                log.exception("falha no loop de avisos")
            time.sleep(intervalo_s)

    t = threading.Thread(target=laco, name="avisos", daemon=True)
    t.start()
    return t
