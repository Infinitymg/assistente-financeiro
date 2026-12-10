"""Acesso ao Supabase (tabelas fin_*). Roda so no servidor, com a chave service_role."""
from datetime import date, datetime, timezone
from functools import lru_cache

from supabase import Client, create_client

from assistente.config import env


@lru_cache
def cliente() -> Client:
    return create_client(env("SUPABASE_URL"), env("SUPABASE_SERVICE_KEY"))


def garantir_usuario(telefone: str) -> dict:
    achou = cliente().table("fin_usuarios").select("*").eq("telefone", telefone).execute().data
    if achou:
        return achou[0]
    try:
        return cliente().table("fin_usuarios").insert({"telefone": telefone}).execute().data[0]
    except Exception as e:
        if "23505" in str(e) or "duplicate" in str(e).lower():  # duas mensagens juntas criaram ao mesmo tempo
            return cliente().table("fin_usuarios").select("*").eq("telefone", telefone).execute().data[0]
        raise


def obter_usuario(usuario_id: str) -> dict | None:
    r = cliente().table("fin_usuarios").select("*").eq("id", usuario_id).execute()
    return r.data[0] if r.data else None


def atualizar_usuario(usuario_id: str, campos: dict) -> dict:
    return cliente().table("fin_usuarios").update(campos).eq("id", usuario_id).execute().data[0]


def inserir_movimento(usuario_id: str, tipo: str, valor_centavos: int, descricao: str,
                      categoria: str | None, data: date, encomenda_id: int | None = None) -> dict:
    linha = {"usuario_id": usuario_id, "tipo": tipo, "valor_centavos": valor_centavos,
             "descricao": descricao, "categoria": categoria, "data": data.isoformat()}
    if encomenda_id:
        linha["encomenda_id"] = encomenda_id
    return cliente().table("fin_movimentos").insert(linha).execute().data[0]


def listar_movimentos(usuario_id: str, ini: date, fim: date, limite: int = 2000) -> list[dict]:
    """Do mais novo pro mais antigo, sem os apagados."""
    return (
        cliente().table("fin_movimentos").select("*")
        .eq("usuario_id", usuario_id).eq("apagado", False)
        .gte("data", ini.isoformat()).lte("data", fim.isoformat())
        .order("data", desc=True).order("id", desc=True).limit(limite).execute().data
    )


def obter_movimento(usuario_id: str, movimento_id: int) -> dict | None:
    r = (
        cliente().table("fin_movimentos").select("*")
        .eq("id", movimento_id).eq("usuario_id", usuario_id).eq("apagado", False).limit(1).execute()
    )
    return r.data[0] if r.data else None


def apagar_movimento(usuario_id: str, movimento_id: int) -> dict | None:
    """Apaga so se for da propria usuaria (o lancamento fica guardado, marcado como apagado).
    Devolve o lancamento apagado (pra confirmar qual foi) ou None."""
    r = (
        cliente().table("fin_movimentos").update({"apagado": True})
        .eq("id", movimento_id).eq("usuario_id", usuario_id).eq("apagado", False).execute()
    )
    return r.data[0] if r.data else None


def atualizar_movimento(usuario_id: str, movimento_id: int, campos: dict) -> dict | None:
    """Corrige um lancamento da propria usuaria. Devolve o lancamento corrigido ou None se nao achou."""
    r = (
        cliente().table("fin_movimentos").update(campos)
        .eq("id", movimento_id).eq("usuario_id", usuario_id).eq("apagado", False).execute()
    )
    return r.data[0] if r.data else None


def apagar_usuario(telefone: str) -> None:
    """Apaga a conta inteira (lancamentos, produtos e historico vao junto pelo on delete cascade).
    Usado pra zerar a conta de teste do chat.bat e quando alguem pede pra apagar tudo (LGPD)."""
    cliente().table("fin_usuarios").delete().eq("telefone", telefone).execute()


def salvar_produto(usuario_id: str, nome: str, nome_chave: str, custo_centavos: int,
                   preco_centavos: int | None, extras: dict | None = None) -> dict:
    """extras: receita (lista de ingredientes) e rendimento, quando veio da ficha tecnica."""
    linha = {"usuario_id": usuario_id, "nome": nome, "nome_chave": nome_chave,
             "custo_centavos": custo_centavos, "preco_centavos": preco_centavos,
             "updated_at": datetime.now(timezone.utc).isoformat()}
    linha.update(extras or {})
    return cliente().table("fin_produtos").upsert(linha, on_conflict="usuario_id,nome_chave").execute().data[0]


def atualizar_produto(usuario_id: str, produto_id: int, campos: dict) -> dict | None:
    campos = {**campos, "updated_at": datetime.now(timezone.utc).isoformat()}
    r = cliente().table("fin_produtos").update(campos).eq("id", produto_id).eq("usuario_id", usuario_id).execute()
    return r.data[0] if r.data else None


def listar_produtos(usuario_id: str) -> list[dict]:
    return cliente().table("fin_produtos").select("*").eq("usuario_id", usuario_id).order("nome").execute().data


# ---------- site (bucket publico) e foto pendente ----------

def subir_arquivo(bucket: str, path: str, conteudo: bytes, tipo: str) -> None:
    cliente().storage.from_(bucket).upload(
        path, conteudo, {"content-type": tipo, "upsert": "true", "cache-control": "60"})


def guardar_foto_pendente(usuario_id: str, path: str) -> None:
    cliente().table("fin_fotos_pendentes").upsert(
        {"usuario_id": usuario_id, "path": path, "criado": datetime.now(timezone.utc).isoformat()},
        on_conflict="usuario_id").execute()


def pegar_foto_pendente(usuario_id: str) -> str | None:
    r = cliente().table("fin_fotos_pendentes").select("path").eq("usuario_id", usuario_id).limit(1).execute()
    return r.data[0]["path"] if r.data else None


def limpar_foto_pendente(usuario_id: str) -> None:
    cliente().table("fin_fotos_pendentes").delete().eq("usuario_id", usuario_id).execute()


def imagem_ja_vista(usuario_id: str, hash_: str) -> str | None:
    """Data (ISO) em que essa mesma imagem ja chegou, ou None. Na primeira vez, marca."""
    r = cliente().table("fin_imagens_vistas").select("criado").eq("usuario_id", usuario_id).eq("hash", hash_).limit(1).execute()
    if r.data:
        return r.data[0]["criado"]
    cliente().table("fin_imagens_vistas").insert({"usuario_id": usuario_id, "hash": hash_}).execute()
    return None


# ---------- avisos automaticos ----------

def marcar_ultima_mensagem(usuario_id: str) -> None:
    cliente().table("fin_usuarios").update({"ultima_msg_em": datetime.now(timezone.utc).isoformat()}).eq("id", usuario_id).execute()


def registrar_aviso(usuario_id: str, chave: str, texto: str) -> bool:
    """True se o aviso e novo (gravou); False se essa chave ja existia (ja mandado ou na fila)."""
    r = cliente().table("fin_avisos").upsert({"usuario_id": usuario_id, "chave": chave, "texto": texto},
                                             on_conflict="usuario_id,chave", ignore_duplicates=True).execute()
    return bool(r.data)


def marcar_avisos_entregues(usuario_id: str, ids: list[int]) -> None:
    if ids:
        cliente().table("fin_avisos").update({"entregue": True}).eq("usuario_id", usuario_id).in_("id", ids).execute()


def avisos_desde(usuario_id: str, desde: datetime, so_pendentes: bool = False) -> list[dict]:
    q = cliente().table("fin_avisos").select("id,chave,texto,criado,entregue").eq("usuario_id", usuario_id).gte("criado", desde.isoformat())
    if so_pendentes:
        q = q.eq("entregue", False)
    return q.order("criado").execute().data


# ---------- encomendas / fiado (a receber) ----------

def inserir_encomenda(usuario_id: str, cliente_nome: str, descricao: str, total: int, recebido: int,
                      data_entrega: date | None, status: str = "aberta") -> dict:
    return cliente().table("fin_encomendas").insert({
        "usuario_id": usuario_id, "cliente": cliente_nome, "descricao": descricao,
        "valor_total_centavos": total, "recebido_centavos": recebido, "status": status,
        "data_entrega": data_entrega.isoformat() if data_entrega else None,
    }).execute().data[0]


def listar_encomendas(usuario_id: str, status: str = "aberta") -> list[dict]:
    return (cliente().table("fin_encomendas").select("*").eq("usuario_id", usuario_id).eq("status", status)
            .order("data_entrega", nullsfirst=False).order("id").limit(200).execute().data)


def obter_encomenda(usuario_id: str, encomenda_id: int) -> dict | None:
    r = cliente().table("fin_encomendas").select("*").eq("id", encomenda_id).eq("usuario_id", usuario_id).execute()
    return r.data[0] if r.data else None


def atualizar_encomenda(usuario_id: str, encomenda_id: int, campos: dict) -> dict | None:
    r = cliente().table("fin_encomendas").update(campos).eq("id", encomenda_id).eq("usuario_id", usuario_id).execute()
    return r.data[0] if r.data else None


# ---------- contas fixas ----------

def salvar_conta(usuario_id: str, nome: str, nome_chave: str, valor: int | None, dia: int,
                 categoria: str | None) -> dict:
    return cliente().table("fin_contas").upsert(
        {"usuario_id": usuario_id, "nome": nome, "nome_chave": nome_chave, "valor_centavos": valor,
         "dia_vencimento": dia, "categoria": categoria, "ativa": True},
        on_conflict="usuario_id,nome_chave").execute().data[0]


def listar_contas(usuario_id: str) -> list[dict]:
    return (cliente().table("fin_contas").select("*").eq("usuario_id", usuario_id).eq("ativa", True)
            .order("dia_vencimento").execute().data)


def desativar_conta(usuario_id: str, conta_id: int) -> bool:
    r = (cliente().table("fin_contas").update({"ativa": False}).eq("id", conta_id)
         .eq("usuario_id", usuario_id).eq("ativa", True).execute())
    return bool(r.data)


def pagamentos_da_competencia(usuario_id: str, competencia: date) -> list[dict]:
    return (cliente().table("fin_contas_pagamentos").select("*").eq("usuario_id", usuario_id)
            .eq("competencia", competencia.isoformat()).execute().data)


def inserir_pagamento(usuario_id: str, conta_id: int, competencia: date, valor: int, movimento_id: int) -> dict:
    return cliente().table("fin_contas_pagamentos").insert({
        "usuario_id": usuario_id, "conta_id": conta_id, "competencia": competencia.isoformat(),
        "valor_centavos": valor, "movimento_id": movimento_id}).execute().data[0]


def historico_carregar(usuario_id: str, limite: int) -> list[dict]:
    r = (
        cliente().table("fin_mensagens").select("conteudo").eq("usuario_id", usuario_id)
        .order("id", desc=True).limit(limite).execute()
    )
    return [linha["conteudo"] for linha in reversed(r.data)]


def historico_salvar(usuario_id: str, entradas: list[dict]) -> None:
    if entradas:
        cliente().table("fin_mensagens").insert(
            [{"usuario_id": usuario_id, "conteudo": e} for e in entradas]).execute()


def marcar_mensagem_processada(wamid: str) -> bool:
    """True na primeira vez que vemos esse id; False se a Meta reenviou."""
    try:
        cliente().table("fin_mensagens_processadas").insert({"wamid": wamid}).execute()
        return True
    except Exception as e:
        if "23505" in str(e) or "duplicate" in str(e).lower():
            return False
        raise


# ---------- lista de compras ----------

def lista_salvar(usuario_id: str, itens: list[dict]) -> list[dict]:
    """Cada item: {nome, chave, quantidade}. Mesmo item (chave) atualiza nome e quantidade em vez de duplicar."""
    linhas = [{"usuario_id": usuario_id, **i} for i in itens]
    return cliente().table("fin_lista_compras").upsert(linhas, on_conflict="usuario_id,chave").execute().data


def lista_itens(usuario_id: str) -> list[dict]:
    return (cliente().table("fin_lista_compras").select("*").eq("usuario_id", usuario_id)
            .order("id").execute().data)


def lista_apagar(usuario_id: str, ids: list[int]) -> int:
    if not ids:
        return 0
    r = (cliente().table("fin_lista_compras").delete().eq("usuario_id", usuario_id).in_("id", ids).execute())
    return len(r.data or [])
