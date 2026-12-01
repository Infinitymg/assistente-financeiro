"""Nucleo: recebe (telefone, texto) e devolve a resposta. Nao sabe nada de WhatsApp."""
import threading

from assistente import avisos, db, historico
from assistente.agente import responder
from assistente.ferramentas import Contexto

_guarda = threading.Lock()
_trancas: dict[str, threading.Lock] = {}


def _tranca(chave: str) -> threading.Lock:
    with _guarda:
        return _trancas.setdefault(chave, threading.Lock())


def processar(telefone: str, texto: str) -> str:
    """Mensagens da mesma pessoa sao atendidas uma por vez (evita misturar o historico)."""
    usuario = db.garantir_usuario(telefone)
    with _tranca(usuario["id"]):
        hist = historico.carregar(usuario["id"])
        ctx = Contexto(usuario_id=usuario["id"], telefone=telefone, primeira_conversa=not hist,
                       nome=usuario.get("nome"), avisos_recentes=avisos.recentes(usuario["id"]))
        antes = len(hist)
        resposta = responder(hist, texto, ctx)
        historico.salvar(usuario["id"], hist[antes:])  # so o novo; em erro nada e salvo
        try:
            db.marcar_ultima_mensagem(usuario["id"])  # abre a janela de 24h dos avisos automaticos
        except Exception:
            pass
        return avisos.entregar_junto(usuario["id"], resposta)
