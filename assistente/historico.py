from assistente import db

LIMITE = 30  # entradas lembradas (conta tambem as chamadas de ferramenta)


def _comecar_em_mensagem_do_cliente(entradas: list[dict]) -> list[dict]:
    """Se o corte caiu no meio de uma chamada de ferramenta, descarta ate a proxima mensagem da usuaria
    (a API recusa resposta de ferramenta sem a chamada que veio antes)."""
    for i, e in enumerate(entradas):
        if e.get("role") == "user":
            return entradas[i:]
    return []


def carregar(usuario_id: str) -> list[dict]:
    return _comecar_em_mensagem_do_cliente(db.historico_carregar(usuario_id, LIMITE))


def salvar(usuario_id: str, novas: list[dict]) -> None:
    db.historico_salvar(usuario_id, novas)
