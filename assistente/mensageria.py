"""Nucleo: recebe (telefone, texto) e devolve a resposta. Nao sabe nada de WhatsApp."""
import re
import threading
import time

from assistente import avisos, db, historico
from assistente.agente import responder
from assistente.ferramentas import Contexto

_guarda = threading.Lock()
_trancas: dict[str, threading.Lock] = {}


JANELA_REPETIDA_S = 300  # mesma frase em ate 5 min, depois de anotar: e reenvio (servidor demorou), nao venda nova
REPETIDA = ("Essa eu já anotei agorinha ✅ Se foi mais uma igual, me manda: outra igual")
_ultima: dict[str, tuple[str, float]] = {}  # usuario -> (frase, quando) da ultima mensagem que anotou algo


def _agora() -> float:
    return time.monotonic()


def _frase(texto: str) -> str:
    return re.sub(r"\s+", " ", (texto or "").lower()).strip(" .!?")


def _tranca(chave: str) -> threading.Lock:
    with _guarda:
        return _trancas.setdefault(chave, threading.Lock())


def processar(telefone: str, texto: str) -> str:
    """Mensagens da mesma pessoa sao atendidas uma por vez (evita misturar o historico)."""
    usuario = db.garantir_usuario(telefone)
    with _tranca(usuario["id"]):
        frase, ultima = _frase(texto), _ultima.get(usuario["id"])
        if ultima and ultima[0] == frase and _agora() - ultima[1] < JANELA_REPETIDA_S:
            return REPETIDA  # a mesma anotacao chegou de novo: nao entra duas vezes no caixa
        hist = historico.carregar(usuario["id"])
        ctx = Contexto(usuario_id=usuario["id"], telefone=telefone, primeira_conversa=not hist,
                       nome=usuario.get("nome"), avisos_recentes=avisos.recentes(usuario["id"]),
                       extras_padrao=usuario.get("extras_padrao_pct"),
                       nome_assistente=usuario.get("nome_assistente"))
        antes = len(hist)
        resposta = responder(hist, texto, ctx)
        historico.salvar(usuario["id"], hist[antes:])  # so o novo; em erro nada e salvo
        if ctx.registros:
            _ultima[usuario["id"]] = (frase, _agora())
        else:
            _ultima.pop(usuario["id"], None)
        try:
            db.marcar_ultima_mensagem(usuario["id"])  # abre a janela de 24h dos avisos automaticos
        except Exception:
            pass
        return avisos.entregar_junto(usuario["id"], resposta)
