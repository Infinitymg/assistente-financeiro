from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

MAX_CENTAVOS = 100_000_000  # R$ 1.000.000,00: acima disso quase certeza que e erro de digitacao/audio


def para_centavos(valor) -> int:
    """Aceita 90, 90.5, "90,50", "R$ 1.234,56". Levanta ValueError se for invalido, zero ou absurdo."""
    if isinstance(valor, bool):
        raise ValueError("valor invalido")
    if isinstance(valor, str):
        t = valor.strip().replace("R$", "").replace(" ", "")
        if "," in t:
            t = t.replace(".", "").replace(",", ".")
        valor = t
    try:
        d = Decimal(str(valor))
    except InvalidOperation:
        raise ValueError("valor invalido")
    if not d.is_finite():
        raise ValueError("valor invalido")
    c = int((d * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    if c <= 0 or c > MAX_CENTAVOS:
        raise ValueError("valor fora do permitido")
    return c


def reais(centavos: int) -> str:
    sinal = "-" if centavos < 0 else ""
    s = f"{abs(centavos) / 100:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sinal}R$ {s}"
