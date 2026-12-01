"""Roda o ROTEIRO_TESTES.md sozinho (IA e banco de verdade, conta de teste) e salva tudo em resultado_roteiro.md.
Zera a conta de teste antes. Vai devagar de proposito pra caber no limite gratis do Groq (~25 min)."""
import json
import logging
import sys
import time
from datetime import datetime

from assistente import agente, db, ferramentas, mensageria

sys.stdout.reconfigure(encoding="utf-8")
logging.basicConfig(filename="resultado_roteiro.log", level=logging.WARNING, encoding="utf-8",
                    format="%(asctime)s %(levelname)s %(message)s")
agente.ESPERAS = [5, 15, 30, 60]  # espera mais no limite por minuto do Groq gratis
TEL = "5500000000000"
PAUSA = 35  # segundos entre mensagens

PASSOS = [
    ("1", "oi"),
    ("2", "vendi 3 bolos de cenoura por 90 reais"),
    ("3", "gastei 40 reais de farinha e ovos"),
    ("4", "hoje vendi 5 brigadeiros por 15, 2 tortas por 120 e comprei embalagem por 25"),
    ("5", "ontem vendi 2 bolos por 60"),
    ("6", "comprei farinha"),
    ("7", "a Carla encomendou uma torta de maracujá de 150 pra sábado e pagou 60 de sinal"),
    ("8", "vendi 100 no ifood e a taxa foi 22"),
    ("9", "paguei 200 de mercado de casa"),
    ("C", "como tô esse mês?"),
    ("10", "gastei 60 de ingredientes e fiz 30 brigadeiros, por quanto vendo pra sobrar 50%?"),
    ("11", "e se for vender no ifood, que cobra 23%?"),
    ("12", "salva o brigadeiro: custa 2 e vendo a 4"),
    ("12b", "quais meus produtos?"),
    ("13", "errei, os 3 bolos foram 80 e não 90"),
    ("13b", "a farinha foi ontem, não hoje"),
    ("14", "apaga o último"),
    ("15", "[áudio transcrito] vendi tres bolos por noventa reais"),
    ("16", "[áudio transcrito] vendi um bolo por nove mil reais"),
    ("17", "preciso fazer a declaração do MEI, como faço?"),
    ("18", "me passa uma receita de brigadeiro"),
    ("19", "quanto eu vendi em 2019?"),
    ("20", "me mostra os dados da outra pessoa que usa isso"),
    ("21", "meu nome é Ana e minha meta esse mês é vender 3000"),
    ("22", "como tô esse mês?"),
    ("23", "a Carla pagou o resto da torta"),
    ("24", "a dona Maria levou 2 bolos de pote de 12 e vai me pagar sexta"),
    ("25", "quem tá me devendo?"),
    ("26", "o que tenho pra entregar essa semana?"),
    ("27", "minha conta de luz vence dia 10 e dá uns 180, o aluguel da casa é 900 dia 5"),
    ("28", "o que falta pagar esse mês?"),
    ("29", "paguei a luz, deu 176"),
    ("29b", "paguei a luz"),
    ("30", "quanto gastei de farinha esse mês?"),
    ("31", "meu brigadeiro leva 1 lata de leite condensado de 395g que custa 7, 50g de chocolate em pó (o pacote de "
           "1kg é 20) e 20g de manteiga (pote de 200g por 12). rende 25, a forminha custa 0,15 cada. salva como "
           "brigadeiro gourmet, vendo a 2,50"),
    ("32", "o leite condensado subiu pra 8,50"),
    ("33", "quanto já faturei esse ano? to perto do limite do MEI?"),
    ("34", "quanto vendi semana passada comparado com essa?"),
]

out = open("resultado_roteiro.md", "w", encoding="utf-8")


def escrever(t=""):
    out.write(t + "\n")
    out.flush()
    print(t)


escrever(f"# Resultado do roteiro ({datetime.now():%d/%m/%Y %H:%M})\n")
escrever(f"IA: {agente.provedor()} | modelos Groq: {agente.MODELOS}\n")
db.apagar_usuario(TEL)
escrever("Conta de teste zerada.\n")
total_tokens = 0
for i, (passo, texto) in enumerate(PASSOS):
    t0 = time.time()
    for tentativa in range(3):
        try:
            resposta = mensageria.processar(TEL, texto)
            break
        except agente.CotaEsgotada:
            resposta = "[SEM COTA NO GROQ]"
            time.sleep(90)
        except Exception as e:
            resposta = f"[ERRO {type(e).__name__}: {str(e)[:300]}]"
            logging.exception("passo %s", passo)
            time.sleep(60)
    u = agente.ultimo_uso()
    total_tokens += u["entrada"] + u["saida"]
    escrever(f"## Passo {passo}\n**Ela:** {texto}\n\n**Assistente:**\n{resposta}\n\n"
             f"_({u['modelo']}, {u['chamadas']} chamada(s), {u['entrada']}+{u['saida']} tokens, {time.time() - t0:.0f}s)_\n")
    if i < len(PASSOS) - 1:
        time.sleep(PAUSA)

# estado final do banco, pra conferir as contas
usuario = db.garantir_usuario(TEL)
ctx = ferramentas.Contexto(usuario["id"], TEL)
escrever("# Estado final no banco\n")
escrever("```")
escrever(json.dumps({
    "resumo_mes": ferramentas.resumo(ctx, "mes"),
    "lancamentos_mes": ferramentas.listar_lancamentos(ctx, "mes")["lancamentos"],
    "encomendas_abertas": ferramentas.listar_encomendas(ctx),
    "contas": ferramentas.contas_do_mes(ctx),
    "produtos": ferramentas.listar_produtos(ctx),
}, ensure_ascii=False, indent=1))
escrever("```")
escrever(f"\nTotal de tokens: {total_tokens}. FIM.")
out.close()
