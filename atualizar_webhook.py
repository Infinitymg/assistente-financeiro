"""Avisa a Meta do endereco novo do tunel (o trycloudflare muda toda vez que o tunel reinicia).
Le o endereco do tunel.log e atualiza a assinatura do webhook do app pela API (sem mexer no painel).
O servidor (iniciar_servidor.bat) precisa estar ligado: a Meta confere o endereco na hora."""
import os
import re
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv(".env")
G = "https://graph.facebook.com/v21.0"


def endereco_do_tunel(espera_s: int = 60) -> str | None:
    fim = time.time() + espera_s
    while time.time() < fim:
        if Path("tunel.log").exists():
            achados = re.findall(r"https://[a-z0-9-]+\.trycloudflare\.com", Path("tunel.log").read_text(errors="ignore"))
            if achados:
                return achados[-1]
        time.sleep(2)
    return None


def main() -> int:
    app_id, segredo, verify = (os.getenv(n) for n in ("META_APP_ID", "META_APP_SECRET", "WHATSAPP_VERIFY_TOKEN"))
    if not (app_id and segredo and verify):
        print("Falta META_APP_ID, META_APP_SECRET ou WHATSAPP_VERIFY_TOKEN no .env")
        return 1
    url = os.getenv("WEBHOOK_URL", "").rstrip("/") or endereco_do_tunel()  # WEBHOOK_URL: servidor fixo (Render)
    if not url:
        print("Nao achei o endereco do tunel no tunel.log. O tunel esta ligado?")
        return 1
    # tenta algumas vezes: o tunel demora uns segundos pra aceitar conexao e o servidor pode estar ligando ainda
    for tentativa in range(8):
        time.sleep(5)
        r = httpx.post(f"{G}/{app_id}/subscriptions", timeout=30, data={
            "object": "whatsapp_business_account", "callback_url": f"{url}/webhook", "verify_token": verify,
            "fields": "messages", "access_token": f"{app_id}|{segredo}"})
        ok = r.status_code == 200 and '"success":true' in r.text.replace(" ", "")
        if ok:
            break
        print(f"tentativa {tentativa + 1} falhou ({r.status_code}); o servidor esta ligado? tentando de novo...")
    msg = f"{'OK' if ok else 'ERRO'}: webhook -> {url}/webhook ({r.status_code} {r.text[:200]})"
    print(msg)
    Path("atualizar_webhook.txt").write_text(msg, encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
