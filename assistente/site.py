"""Site vitrine da dona (SITE_TELEFONE): publica cardapio.json e as fotos no bucket publico 'site' do Supabase.
So nome, categoria, descricao, preco e foto saem daqui. Custo, margem, receita e vendas NUNCA vao pro site."""
import json
import logging
import os
import uuid
from datetime import datetime, timezone

from assistente import db
from assistente.config import normalizar_telefone
from assistente.dinheiro import reais

log = logging.getLogger("assistente")
BUCKET = "site"
ARQUIVO = "cardapio.json"
FOTO_MAX = 5 * 1024 * 1024
TIPOS_FOTO = {"image/jpeg": "jpg", "image/png": "png"}


def dona() -> str | None:
    valor = os.getenv("SITE_TELEFONE", "").strip()
    return normalizar_telefone(valor) if valor else None


def e_dona(ctx) -> bool:
    d = dona()
    return bool(d) and normalizar_telefone(ctx.telefone) == d


def url_publica(path: str) -> str:
    return f"{os.getenv('SUPABASE_URL', '').rstrip('/')}/storage/v1/object/public/{BUCKET}/{path}"


def link_do_site() -> str | None:
    return os.getenv("SITE_URL") or None


def cardapio(produtos: list[dict]) -> dict:
    """Lista publica: so produtos marcados no_site, so campos publicos (lista branca, nunca copia o produto)."""
    visiveis = [p for p in produtos if p.get("no_site")]
    visiveis.sort(key=lambda p: ((p.get("categoria") or "Outros").lower(), p.get("ordem") or 0, p["nome"].lower()))
    itens = [{
        "nome": p["nome"],
        "categoria": p.get("categoria") or "Outros",
        "descricao": p.get("descricao") or "",
        "preco": reais(p["preco_centavos"]) if p.get("preco_centavos") else None,
        "foto": url_publica(p["foto_path"]) if p.get("foto_path") else None,
    } for p in visiveis]
    return {"atualizado": datetime.now(timezone.utc).isoformat(timespec="seconds"), "itens": itens}


def publicar(ctx) -> bool:
    """Regera o cardapio.json da dona. Falha aqui nunca derruba a resposta pra Ana: so loga."""
    if not e_dona(ctx):
        return False
    try:
        dados = cardapio(db.listar_produtos(ctx.usuario_id))
        db.subir_arquivo(BUCKET, ARQUIVO, json.dumps(dados, ensure_ascii=False).encode("utf-8"), "application/json")
        return True
    except Exception:
        log.exception("falha ao publicar o cardapio do site")
        return False


def guardar_foto(usuario_id: str, conteudo: bytes, mime: str) -> str:
    """Sobe a foto (nome aleatorio) e deixa como pendente ate a Ana dizer de qual doce e."""
    ext = TIPOS_FOTO.get((mime or "").split(";")[0].strip().lower())
    if not ext:
        raise ValueError("formato de foto nao aceito")
    if not conteudo or len(conteudo) > FOTO_MAX:
        raise ValueError("foto vazia ou grande demais")
    path = f"fotos/{uuid.uuid4().hex}.{ext}"
    db.subir_arquivo(BUCKET, path, conteudo, f"image/{'jpeg' if ext == 'jpg' else 'png'}")
    db.guardar_foto_pendente(usuario_id, path)
    return path
