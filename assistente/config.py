import os
import re
from pathlib import Path

from dotenv import load_dotenv

# .env: primeiro o desta pasta (e das pastas acima); se nao achar, usa o do projeto irmao Agente-Agendamento
load_dotenv()
load_dotenv(Path(__file__).resolve().parents[2] / "Agente-Agendamento" / ".env")  # nao sobrescreve o que ja foi lido

FUSO = "America/Sao_Paulo"


def env(nome: str) -> str:
    valor = os.getenv(nome)
    if not valor:
        raise RuntimeError(f"Falta a variavel {nome} no arquivo .env")
    return valor


def normalizar_telefone(telefone: str) -> str:
    """So digitos. Celular BR que chega sem o 9 (55 + DDD + 8 digitos) ganha o 9, pra o mesmo
    numero nunca virar duas contas."""
    d = re.sub(r"\D", "", telefone or "")
    if d.startswith("55") and len(d) == 12:
        d = d[:4] + "9" + d[4:]
    return d


def autorizados() -> set[str]:
    """Numeros que podem usar o assistente (NUMEROS_AUTORIZADOS, separados por virgula).
    Vazio = ninguem: protege a cota gratuita da IA contra gente desconhecida."""
    bruto = os.getenv("NUMEROS_AUTORIZADOS", "")
    return {normalizar_telefone(x) for x in bruto.split(",") if x.strip()}
