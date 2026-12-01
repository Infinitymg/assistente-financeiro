"""Audio do WhatsApp -> texto (Whisper no Groq, gratis). Baixa o audio da Meta e transcreve."""
import os
from urllib.parse import urlparse

import groq
import httpx

from assistente.config import env

GRAPH = "https://graph.facebook.com/v21.0"
MAX_BYTES = 8 * 1024 * 1024
HOSTS_META = ("fbsbx.com", "facebook.com", "fbcdn.net", "whatsapp.net")


def baixar_midia(media_id: str, max_bytes: int = MAX_BYTES) -> bytes:
    return _baixar(media_id, max_bytes)[0]


def baixar_imagem(media_id: str, max_bytes: int = 5 * 1024 * 1024) -> tuple[bytes, str]:
    """(conteudo, mime) de uma foto do WhatsApp, com o mesmo cuidado do audio."""
    return _baixar(media_id, max_bytes)


def _baixar(media_id: str, max_bytes: int) -> tuple[bytes, str]:
    cab = {"Authorization": f"Bearer {env('WHATSAPP_TOKEN')}"}
    meta = httpx.get(f"{GRAPH}/{media_id}", headers=cab, timeout=20)
    meta.raise_for_status()
    info = meta.json()
    url = info.get("url") or ""
    host = urlparse(url).hostname or ""
    # so manda o token pra servidores da Meta
    if not url.startswith("https://") or not any(host == h or host.endswith("." + h) for h in HOSTS_META):
        raise ValueError("endereco de midia inesperado")
    if int(info.get("file_size") or 0) > max_bytes:
        raise ValueError("midia muito grande")
    r = httpx.get(url, headers=cab, timeout=30)
    r.raise_for_status()
    if len(r.content) > max_bytes:
        raise ValueError("midia muito grande")
    return r.content, str(info.get("mime_type") or "")


def transcrever(audio: bytes) -> str:
    cliente = groq.Groq(api_key=env("GROQ_API_KEY"), timeout=60)
    r = cliente.audio.transcriptions.create(
        file=("audio.ogg", audio), model=os.getenv("GROQ_STT_MODEL", "whisper-large-v3-turbo"), language="pt")
    return (getattr(r, "text", "") or "").strip()


def audio_para_texto(media_id: str) -> str:
    return transcrever(baixar_midia(media_id))
