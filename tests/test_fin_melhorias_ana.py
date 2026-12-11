"""Melhorias tiradas do uso real da Ana: gastos extras padrao, ficha mais limpa, mensagem repetida sem anotar
duas vezes e preco a partir do lucro que ela quer."""
from assistente import db, historico, mensageria
from assistente.ferramentas import Contexto, executar

CAIXINHA = [{"nome": "caixinha", "preco_pacote_reais": 1.40, "tamanho_pacote": 1, "quantidade_usada": 1},
            {"nome": "2 brigadeiros", "preco_pacote_reais": 1.80, "tamanho_pacote": 2, "quantidade_usada": 2}]
LEITE = [{"nome": "leite condensado", "preco_pacote_reais": 7, "tamanho_pacote": 395, "quantidade_usada": 200}]


def ex(nome, ctx, **args):
    return executar(nome, args, ctx)


def test_primeira_vez_que_ela_diz_os_gastos_extras_vira_o_padrao(banco):
    r = ex("custo_receita", Contexto("u1", "t"), ingredientes=CAIXINHA, rendimento=1, extras_percentual=20)
    assert "R$ 3,84" in r["confirmacao"]  # (1,40 + 1,80) + 20%
    assert banco.usuarios["u1"]["extras_padrao_pct"] == 20
    assert "padrão" in r["confirmacao"]


def test_com_padrao_salvo_os_gastos_extras_entram_sozinhos(banco):
    banco.usuarios["u1"] = {"id": "u1", "extras_padrao_pct": 20}
    r = ex("custo_receita", Contexto("u1", "t", extras_padrao=20), ingredientes=CAIXINHA, rendimento=1)
    assert "R$ 3,84" in r["confirmacao"] and "20%" in r["confirmacao"]


def test_ela_pode_pedir_uma_ficha_sem_gastos_extras(banco):
    r = ex("custo_receita", Contexto("u1", "t", extras_padrao=20), ingredientes=CAIXINHA, rendimento=1,
           extras_percentual=0)
    assert "R$ 3,20" in r["confirmacao"] and "gás" not in r["confirmacao"]


def test_outro_percentual_vale_so_pra_essa_ficha(banco):
    banco.usuarios["u1"] = {"id": "u1", "extras_padrao_pct": 20}
    r = ex("custo_receita", Contexto("u1", "t", extras_padrao=20), ingredientes=CAIXINHA, rendimento=1,
           extras_percentual=30)
    assert "R$ 4,16" in r["confirmacao"]
    assert banco.usuarios["u1"]["extras_padrao_pct"] == 20


def test_configurar_muda_ou_tira_o_padrao(banco):
    ctx = Contexto("u1", "t")
    assert ex("configurar", ctx, extras_padrao_percentual=25)["ok"] is True
    assert banco.usuarios["u1"]["extras_padrao_pct"] == 25
    ex("configurar", ctx, extras_padrao_percentual=0)
    assert banco.usuarios["u1"]["extras_padrao_pct"] is None


def test_ficha_mostra_so_o_valor_quando_ela_deu_o_custo_do_que_usou(banco):
    txt = ex("custo_receita", Contexto("u1", "t"), ingredientes=CAIXINHA, rendimento=1)["confirmacao"]
    assert "- caixinha: R$ 1,40" in txt and "- 2 brigadeiros: R$ 1,80" in txt
    assert "pacote" not in txt


def test_ficha_continua_mostrando_a_conta_quando_usa_parte_do_pacote(banco):
    txt = ex("custo_receita", Contexto("u1", "t"), ingredientes=LEITE, rendimento=1)["confirmacao"]
    assert "pacote R$ 7,00 (395), usa 200" in txt


def _mundo(monkeypatch, registra=True):
    guardado, chamadas = [], []
    monkeypatch.setattr(db, "garantir_usuario", lambda tel: {"id": "u-" + tel, "nome": "Ana"})
    monkeypatch.setattr(historico, "carregar", lambda uid: [m for u, m in guardado if u == uid])
    monkeypatch.setattr(historico, "salvar", lambda uid, novas: guardado.extend((uid, m) for m in novas))

    def responder(hist, texto, ctx):
        chamadas.append(texto)
        if registra:
            ctx.registros.append("registrar_venda")  # a IA anotou algo
        hist += [{"role": "user", "content": texto}, {"role": "assistant", "content": "✅ anotado"}]
        return "✅ anotado"

    monkeypatch.setattr(mensageria, "responder", responder)
    mensageria._ultima.clear()
    return chamadas


def test_mesma_venda_mandada_de_novo_logo_depois_nao_e_anotada_duas_vezes(monkeypatch):
    chamadas = _mundo(monkeypatch)
    assert mensageria.processar("5534999990000", "vendi 20 brigadeiros a 10") == "✅ anotado"
    resp = mensageria.processar("5534999990000", "Vendi 20 brigadeiros a 10 ")
    assert chamadas == ["vendi 20 brigadeiros a 10"]
    assert "já anotei" in resp and "outra igual" in resp


def test_repetir_conversa_sem_anotacao_passa_normal(monkeypatch):
    chamadas = _mundo(monkeypatch, registra=False)
    mensageria.processar("5534999990000", "quanto vendi hoje?")
    mensageria.processar("5534999990000", "quanto vendi hoje?")
    assert len(chamadas) == 2


def test_outra_pessoa_ou_texto_diferente_passa_normal(monkeypatch):
    chamadas = _mundo(monkeypatch)
    mensageria.processar("5534999990000", "vendi 20 brigadeiros a 10")
    mensageria.processar("5534888880000", "vendi 20 brigadeiros a 10")
    mensageria.processar("5534999990000", "vendi 21 brigadeiros a 10")
    assert len(chamadas) == 3


def test_depois_de_alguns_minutos_a_mesma_frase_e_outra_venda(monkeypatch):
    chamadas = _mundo(monkeypatch)
    relogio = [1000.0]
    monkeypatch.setattr(mensageria, "_agora", lambda: relogio[0])
    mensageria.processar("5534999990000", "vendi 20 brigadeiros a 10")
    relogio[0] += mensageria.JANELA_REPETIDA_S + 1
    mensageria.processar("5534999990000", "vendi 20 brigadeiros a 10")
    assert len(chamadas) == 2


def test_prompt_manda_calcular_o_preco_quando_ela_diz_o_lucro_que_quer():
    from assistente.prompt import FIXO
    assert "sugerir_preco" in FIXO and "lucro que quer" in FIXO
