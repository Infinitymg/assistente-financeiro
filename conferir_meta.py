"""Confere a ligacao com a Meta e inscreve a conta do WhatsApp (WABA) no app, se faltar.
Resultado em conferir_meta.txt (sem mostrar o token)."""
import os
import httpx
from dotenv import load_dotenv

load_dotenv(".env")
G = "https://graph.facebook.com/v21.0"
TOKEN = os.getenv("WHATSAPP_TOKEN")
PID = os.getenv("WHATSAPP_PHONE_NUMBER_ID")
WABA = "1013481275173479"
cab = {"Authorization": f"Bearer {TOKEN}"}
linhas = []


def anota(t):
    linhas.append(t)
    print(t)


r = httpx.get(f"{G}/{PID}", params={"fields": "display_phone_number,verified_name,quality_rating,name_status,code_verification_status,platform_type,status,messaging_limit_tier"}, headers=cab, timeout=20)
anota(f"numero: {r.status_code} {r.text[:300]}")
r = httpx.get(f"{G}/{WABA}/subscribed_apps", headers=cab, timeout=20)
anota(f"apps inscritos antes: {r.status_code} {r.text[:400]}")
r = httpx.post(f"{G}/{WABA}/subscribed_apps", headers=cab, timeout=20)
anota(f"inscrever app: {r.status_code} {r.text[:300]}")
r = httpx.get(f"{G}/{WABA}/subscribed_apps", headers=cab, timeout=20)
anota(f"apps inscritos depois: {r.status_code} {r.text[:400]}")
open("conferir_meta.txt", "w", encoding="utf-8").write("\n".join(linhas))
