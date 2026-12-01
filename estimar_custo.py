"""Estimativa de quanto o Claude Haiku custaria por mes pro uso da Ana. Rode: python estimar_custo.py
Os tamanhos saem do proprio codigo (prompt + ferramentas). Tokens estimados por 3 caracteres = 1 token (conta
conservadora pra portugues; o numero real aparece no chat.bat depois de cada resposta)."""
import json

from assistente import agente
from assistente.prompt import FIXO

DOLAR = 5.30  # R$ por US$ ja com IOF de cartao internacional (~5,10 + 3,5%). Ajuste se mudar muito.
ENTRADA, SAIDA = agente.PRECOS["claude-haiku-5-5"]  # US$ por milhao de tokens
tk = lambda s: round(len(s) / 3.0)

fixo = tk(FIXO) + tk(json.dumps(agente.TOOLS_CLAUDE, ensure_ascii=False))  # vai pro cache
dia = 90
historico = 2500   # ~30 entradas de conversa
saida = 180        # resposta + chamada de ferramenta
# mistura tipica: 60% anotar (1 chamada, resposta pronta), 30% perguntar caixa/encomendas (2), 10% preco/receita (3)
chamadas_por_msg = 0.6 * 1 + 0.3 * 2 + 0.1 * 3


def custo_msg(cache_hit: float) -> float:
    """cache_hit = fracao das chamadas que acham a parte fixa no cache (5 min)."""
    por_chamada_sem = (fixo + dia + historico) * ENTRADA + saida * SAIDA
    por_chamada_com = (fixo * 0.1 + dia + historico) * ENTRADA + saida * SAIDA
    gravar = fixo * 0.25 * ENTRADA  # gravar no cache custa 25% a mais, uma vez
    media = cache_hit * por_chamada_com + (1 - cache_hit) * (por_chamada_sem + gravar)
    return media * chamadas_por_msg / 1_000_000


print(f"Parte fixa (instrucoes + ferramentas): ~{fixo} tokens | historico ~{historico} | {chamadas_por_msg:.1f} chamadas/msg")
print(f"Preco Haiku 5.5: US$ {ENTRADA}/milhao entrada, US$ {SAIDA}/milhao saida | dolar R$ {DOLAR:.2f}\n")
print(f"{'mensagens/dia':>14} | {'sem cache /mes':>15} | {'com cache /mes':>15} | {'US$ 5 duram':>12}")
for por_dia in (10, 20, 40, 80):
    mes = por_dia * 30
    sem, com = custo_msg(0) * mes, custo_msg(0.5) * mes
    print(f"{por_dia:>14} | R$ {sem * DOLAR:>6.2f} (${sem:.2f}) | R$ {com * DOLAR:>6.2f} (${com:.2f}) | "
          f"{5 / com:>7.0f} meses")
