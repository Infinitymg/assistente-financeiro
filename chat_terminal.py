"""Conversa de teste no terminal (banco e IA reais, sem WhatsApp).
Comandos: /zerar (apaga a conta de teste pra comecar do zero), /ajuda, sair."""
import os
import sys

from assistente import agente, db, mensageria

sys.stdout.reconfigure(encoding="utf-8")
TELEFONE_TESTE = "5500000000000"  # conta de teste, separada das reais
AJUDA = """Comandos:
  /zerar  apaga TUDO da conta de teste (lancamentos, produtos e conversa) pra rodar o roteiro do zero
  /ajuda  mostra isto
  sair    fecha
Pra simular audio, comece a frase com: [áudio transcrito] """


def checar_config() -> bool:
    """Avisa logo no comeco o que falta no .env, em vez de dar erro esquisito na primeira mensagem."""
    faltando = [v for v in ("SUPABASE_URL", "SUPABASE_SERVICE_KEY") if not os.getenv(v)]
    if agente.provedor() == "claude" and not os.getenv("ANTHROPIC_API_KEY"):
        faltando.append("ANTHROPIC_API_KEY (ou PROVEDOR_IA=groq)")
    if not os.getenv("GROQ_API_KEY"):
        print("[Aviso: sem GROQ_API_KEY. Sem reserva se o Claude falhar, e audio nao funciona no WhatsApp.]")
    if faltando:
        print("Falta no .env: " + ", ".join(faltando))
        return False
    try:
        db.cliente().table("fin_usuarios").select("id").limit(1).execute()
    except Exception as e:
        print(f"Nao consegui falar com o Supabase ({type(e).__name__}). Ele pode estar pausado: "
              "entre no painel do Supabase e clique em 'Restore project'.")
        return False
    return True


print("Assistente financeiro (teste). Ex.: vendi 3 bolos por 90 | gastei 40 de farinha | como to esse mes?")
if not checar_config():
    sys.exit(1)
modelo = os.getenv("ANTHROPIC_MODEL", agente.MODELO_CLAUDE_PADRAO) if agente.provedor() == "claude" else agente.modelo_atual()
print(f"IA principal: {agente.provedor()} ({modelo}). Digite /ajuda pra ver os comandos.")
total = 0.0
while True:
    texto = input("\nvoce> ").strip()
    if texto.lower() in ("sair", "exit"):
        break
    if not texto:
        continue
    if texto.lower() == "/ajuda":
        print(AJUDA)
        continue
    if texto.lower() == "/zerar":
        if input("Apagar tudo da conta de teste? (s/n) ").strip().lower() == "s":
            db.apagar_usuario(TELEFONE_TESTE)
            print("[Conta de teste zerada. A proxima mensagem conta como primeira conversa.]")
        continue
    try:
        resposta = mensageria.processar(TELEFONE_TESTE, texto)
    except agente.CotaEsgotada:
        print("\n[Nenhuma IA disponivel agora (sem cota ou sem credito). Espere uns minutos e mande de novo.]")
        continue
    except Exception as e:  # nao fecha o programa: mostra o erro resumido e segue
        print(f"\n[Erro: {type(e).__name__}: {str(e)[:400]}]")
        continue
    u = agente.ultimo_uso()
    custo = agente.custo_usd(u["modelo"], u["entrada"], u["saida"], u["cache_lido"], u["cache_gravado"])
    total += custo
    print("\nassistente>", resposta)
    cache = f", cache {u['cache_lido']} lidos/{u['cache_gravado']} gravados" if u["cache_lido"] or u["cache_gravado"] else ""
    print(f"[{u['modelo']} | {u['chamadas']} chamada(s) | {u['entrada']} tokens de entrada{cache}, {u['saida']} de saida | "
          f"~US$ {custo:.5f} (sessao ~US$ {total:.4f} = R$ {total * 5.3:.3f})]")
