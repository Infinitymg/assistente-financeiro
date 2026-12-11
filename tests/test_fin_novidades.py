"""Funcoes novas: encomendas/fiado, contas fixas, meta, busca, comparacao, MEI e ficha tecnica."""
import pytest

from assistente import agente
from assistente.agente import Chamada, Resposta
from assistente.ferramentas import Contexto, executar, teto_mei

CTX = Contexto("u1", "5534999990000")
OUTRA = Contexto("u2", "5534888880000")


def ex(_ferramenta, ctx=CTX, **args):
    return executar(_ferramenta, args, ctx)


def reg(tipo, valor, desc="x", cat=None, data=None, ctx=CTX):
    a = {"tipo": tipo, "valor_reais": valor, "descricao": desc}
    if cat:
        a["categoria"] = cat
    if data:
        a["data"] = data
    return executar("registrar_lancamento", a, ctx)


# ---------- encomendas e fiado ----------

def test_encomenda_com_sinal_entra_no_caixa_e_resto_fica_a_receber(banco):
    r = ex("registrar_encomenda", cliente="Carla", descricao="torta de maracujá", valor_total_reais=150,
           sinal_reais=60, data_entrega="2026-11-28")
    assert r["ok"] and r["falta_receber"] == "R$ 90,00" and r["entrega"] == "sáb 28/11"
    assert "R$ 60,00" in r["confirmacao"] and "R$ 90,00" in r["confirmacao"]
    assert len(banco) == 1 and banco[0]["valor_centavos"] == 6000 and banco[0]["encomenda_id"] == r["id"]
    res = ex("resumo", periodo="mes")
    assert res["entradas"] == "R$ 60,00"
    assert res["a_receber_de_encomendas_e_fiado"] == {"qtd": 1, "total": "R$ 90,00"}


def test_receber_restante_quita_e_lanca_entrada(banco):
    eid = ex("registrar_encomenda", cliente="Carla", descricao="torta", valor_total_reais=150, sinal_reais=60,
             data_entrega="2026-11-28")["id"]
    parcial = ex("receber_encomenda", id=eid, valor_reais=40)
    assert parcial["falta_receber"] == "R$ 50,00" and "Ainda falta" in parcial["confirmacao"]
    assert "erro" in ex("receber_encomenda", id=eid, valor_reais=999)  # mais do que falta
    final = ex("receber_encomenda", id=eid)  # sem valor = o que faltava
    assert final["status"] == "paga" and "quitada" in final["confirmacao"]
    assert ex("resumo", periodo="mes")["entradas"] == "R$ 150,00"
    assert "erro" in ex("receber_encomenda", id=eid)  # ja quitada
    assert ex("listar_encomendas")["qtd"] == 0


def test_fiado_sem_sinal_nao_entra_no_caixa(banco):
    r = ex("registrar_encomenda", cliente="Dona Maria", descricao="2 bolos de pote", valor_total_reais=24,
           data_entrega="2026-11-24")
    assert r["ok"] and banco == [] and "a receber" in r["confirmacao"]
    assert ex("listar_encomendas", filtro="hoje")["qtd"] == 1


def test_pago_na_hora_vira_encomenda_quitada(banco):
    r = ex("registrar_encomenda", cliente="Bia", descricao="bolo", valor_total_reais=80, sinal_reais=80,
           data_entrega="2026-11-29")
    assert r["status"] == "paga" and ex("listar_encomendas")["qtd"] == 0 and len(banco) == 1


def test_filtros_de_encomenda(banco):
    for cliente, entrega in [("A", "2026-11-25"), ("B", "2026-11-28"), ("C", "2026-12-10"), ("D", "2026-11-20")]:
        ex("registrar_encomenda", cliente=cliente, descricao="bolo", valor_total_reais=100, data_entrega=entrega)
    nomes = lambda f: [e["cliente"] for e in ex("listar_encomendas", filtro=f)["encomendas"]]
    assert nomes("amanha") == ["A"]
    assert sorted(nomes("semana")) == ["A", "B"]
    assert nomes("atrasadas") == ["D"]
    abertas = ex("listar_encomendas")
    assert abertas["qtd"] == 4 and abertas["total_a_receber"] == "R$ 400,00"
    assert next(e for e in abertas["encomendas"] if e["cliente"] == "D")["atrasada"]


@pytest.mark.parametrize("args", [
    {"cliente": "", "descricao": "bolo", "valor_total_reais": 100},
    {"cliente": "A", "descricao": "bolo", "valor_total_reais": 0},
    {"cliente": "A", "descricao": "bolo", "valor_total_reais": 100, "sinal_reais": 150},
    {"cliente": "A", "descricao": "bolo", "valor_total_reais": 100, "data_entrega": "2028-01-01"},
])
def test_encomenda_invalida_nao_grava(banco, args):
    assert "erro" in executar("registrar_encomenda", args, CTX)
    assert banco == [] and banco.encomendas == []


def test_cancelar_mantem_sinal_e_some_do_a_receber(banco):
    eid = ex("registrar_encomenda", cliente="Carla", descricao="torta", valor_total_reais=150, sinal_reais=60)["id"]
    r = ex("cancelar_encomenda", id=eid)
    assert r["ok"] and r["sinal_ja_recebido"] == "R$ 60,00"
    assert ex("listar_encomendas")["qtd"] == 0 and ex("resumo", periodo="mes")["entradas"] == "R$ 60,00"


def test_encomenda_de_outra_pessoa_nao_aparece_nem_recebe(banco):
    eid = ex("registrar_encomenda", cliente="Carla", descricao="torta", valor_total_reais=150)["id"]
    assert ex("listar_encomendas", ctx=OUTRA)["qtd"] == 0
    assert "erro" in ex("receber_encomenda", ctx=OUTRA, id=eid)
    assert "erro" in ex("cancelar_encomenda", ctx=OUTRA, id=eid)


# ---------- contas fixas ----------

def test_contas_do_mes_e_pagar(banco):
    luz = ex("cadastrar_conta", nome="Luz", dia_vencimento=10, valor_reais=180, categoria="gás e energia")["id"]
    aluguel = ex("cadastrar_conta", nome="Aluguel da casa", dia_vencimento=5, valor_reais=900, categoria="pessoal")["id"]
    das = ex("cadastrar_conta", nome="DAS MEI", dia_vencimento=20)["id"]  # valor varia
    internet = ex("cadastrar_conta", nome="Internet", dia_vencimento=30, valor_reais=100)["id"]
    s = ex("contas_do_mes")
    situ = {c["nome"]: c for c in s["contas"]}
    assert situ["Luz"]["situacao"] == "atrasada" and situ["Internet"]["faltam_dias"] == 6
    assert s["qtd_pendentes"] == 4 and s["total_pendente"] == "R$ 1.180,00"

    r = ex("pagar_conta", id=luz)
    assert r["ok"] and r["valor"] == "R$ 180,00" and r["categoria"] == "gás e energia"
    assert "erro" in ex("pagar_conta", id=luz)  # ja paga no mes
    assert "erro" in ex("pagar_conta", id=das)  # sem valor fixo: tem que perguntar
    assert ex("pagar_conta", id=das, valor_reais=76.9)["valor"] == "R$ 76,90"
    ex("pagar_conta", id=aluguel)
    res = ex("resumo", periodo="mes")
    assert res["saidas"] == "R$ 256,90" and res["retiradas_pessoais"] == "R$ 900,00"  # aluguel da casa fora do negocio
    assert res["contas_do_mes_pendentes"] == {"qtd": 1, "total": "R$ 100,00"}
    assert ex("remover_conta", id=internet)["ok"]
    assert "contas_do_mes_pendentes" not in ex("resumo", periodo="mes")


def test_conta_dia_31_em_mes_curto(banco):
    cid = ex("cadastrar_conta", nome="Aluguel", dia_vencimento=31, valor_reais=500)["id"]
    assert ex("contas_do_mes")["contas"][0]["vence"] == "seg 30/11"
    assert ex("cadastrar_conta", nome="X", dia_vencimento=32).get("erro")
    assert "erro" in ex("pagar_conta", ctx=OUTRA, id=cid)


# ---------- meta, nome, comparacao, busca, MEI ----------

def test_meta_do_mes(banco):
    assert "R$ 3.000,00" in ex("configurar", meta_mensal_reais=3000, nome="Ana")["confirmacao"]
    reg("entrada", 1000, "bolos")
    m = ex("resumo", periodo="mes")["meta"]
    # 24/11: faltam 2000 em 7 dias (24 a 30) -> 285,71 por dia
    assert m["falta"] == "R$ 2.000,00" and m["dias_restantes_contando_hoje"] == 7
    assert m["precisa_vender_por_dia"] == "R$ 285,71" and m["percentual"] == 33.3
    ex("configurar", meta_mensal_reais=0)
    assert "meta" not in ex("resumo", periodo="mes")


def test_comparacao_com_mesmo_periodo_do_mes_passado(banco):
    reg("entrada", 500, "bolos", data="2026-11-10")
    reg("entrada", 400, "bolos", data="2026-10-15")
    reg("entrada", 999, "bolos", data="2026-10-28")  # depois do dia 24: fora da comparacao justa
    c = ex("resumo", periodo="mes")["comparacao"]
    assert c["entradas"] == "R$ 400,00" and c["variacao_entradas_percentual"] == 25.0 and "01/10 a 24/10" in c["com"]


def test_busca_soma_so_o_que_bate(banco):
    reg("saida", 7.5, "Leite condensado", "ingredientes")
    reg("saida", 15, "2 latas de leite condensado", "ingredientes")
    reg("saida", 30, "farinha")
    reg("entrada", 100, "venda iFood")
    r = ex("listar_lancamentos", periodo="mes", busca="leite condensado")
    assert r["qtd"] == 2 and r["total_saidas"] == "R$ 22,50"
    assert ex("listar_lancamentos", periodo="mes", busca="ifood")["total_entradas"] == "R$ 100,00"
    assert ex("listar_lancamentos", ctx=OUTRA, periodo="mes", busca="leite")["qtd"] == 0


def test_resumo_de_datas_especificas_e_ontem(banco):
    reg("entrada", 60, "bolos", data="2026-11-23")
    reg("entrada", 90, "bolos")
    assert ex("resumo", periodo="ontem")["entradas"] == "R$ 60,00"
    assert ex("resumo", data_inicio="2026-11-01", data_fim="2026-11-23")["entradas"] == "R$ 60,00"


def test_teto_do_mei(banco):
    assert teto_mei(2026) == 81_000_00 and teto_mei(2027) == 110_000_00 and teto_mei(2030) == 140_000_00
    reg("entrada", 50_000, "vendas do ano", data="2026-03-01")
    assert ex("resumo", periodo="mes").get("mei") is None  # 61,7% do teto: no resumo do mes ainda nao aparece
    m = ex("resumo", periodo="ano")["mei"]
    assert m["percentual_do_teto"] == 61.7 and not m["aviso"]
    reg("entrada", 16_000, "novembro")  # 66 mil = 81,5%
    r = ex("resumo", periodo="mes")
    assert r["mei"]["aviso"] and r["mei"]["falta_pro_teto"] == "R$ 15.000,00"


# ---------- ficha tecnica ----------

BRIGADEIRO = [
    {"nome": "leite condensado", "preco_pacote_reais": 7, "tamanho_pacote": 395, "quantidade_usada": 395},
    {"nome": "chocolate em pó", "preco_pacote_reais": 20, "tamanho_pacote": 1000, "quantidade_usada": 50},
    {"nome": "manteiga", "preco_pacote_reais": 12, "tamanho_pacote": 200, "quantidade_usada": 20},
]


def test_custo_receita(banco):
    # 7 + 1 + 1,20 = 9,20; +10% gas = 10,12; /25 = 0,4048 + 0,15 embalagem = 0,5548 -> 0,55
    r = ex("custo_receita", ingredientes=BRIGADEIRO, rendimento=25, embalagem_por_unidade_reais=0.15,
           extras_percentual=10, salvar_como="Brigadeiro tradicional", preco_venda_reais=2.5)
    assert r["custo_ingredientes"] == "R$ 9,20" and r["custo_receita_inteira"] == "R$ 10,12"
    assert r["custo_por_unidade"] == "R$ 0,55" and r["custo_por_ingrediente"][0]["ingrediente"] == "leite condensado"
    assert r["produto_salvo"]["margem_percentual"] == 78.0 and r["produto_salvo"]["tem_ficha_tecnica"]


def test_ingrediente_subiu_recalcula_produtos(banco):
    ex("custo_receita", ingredientes=BRIGADEIRO, rendimento=25, salvar_como="Brigadeiro", preco_venda_reais=2)
    ex("salvar_produto", nome="Bolo simples", custo_reais=10, preco_reais=30)  # sem ficha: nao muda
    r = ex("atualizar_ingrediente", nome="Leite Condensado", preco_pacote_reais=9)
    assert r["ok"] and len(r["produtos_atualizados"]) == 1
    p = r["produtos_atualizados"][0]
    # antes 9,20/25 = 0,37; agora 11,20/25 = 0,45
    assert (p["custo_antes"], p["custo_agora"], p["margem_agora_percentual"]) == ("R$ 0,37", "R$ 0,45", 77.5)
    assert "erro" in ex("atualizar_ingrediente", nome="morango", preco_pacote_reais=10)


@pytest.mark.parametrize("ingredientes", [
    [], "leite", [{"nome": "leite", "preco_pacote_reais": 7}],
    [{"nome": "leite", "preco_pacote_reais": 7, "tamanho_pacote": 0, "quantidade_usada": 10}],
])
def test_custo_receita_invalido(banco, ingredientes):
    assert "erro" in ex("custo_receita", ingredientes=ingredientes, rendimento=10)
    assert banco.produtos == {}


# ---------- resposta pronta (sem segunda chamada da IA) ----------

def _fila(monkeypatch, *respostas):
    fila, chamadas = list(respostas), []
    monkeypatch.setattr(agente, "_chamar", lambda s, h, temperatura=0.2: chamadas.append(1) or fila.pop(0))
    return chamadas


def _reg(id, valor, desc, extra=""):
    return Chamada(id, "registrar_lancamento",
                   f'{{"tipo": "entrada", "valor_reais": {valor}, "descricao": "{desc}"{extra}}}')


def test_varios_lancamentos_de_uma_vez_viram_confirmacao_pronta(banco, monkeypatch):
    chamadas = _fila(monkeypatch,
                     Resposta("", [_reg("t1", 90, "3 bolos"),
                                   Chamada("t2", "registrar_lancamento",
                                           '{"tipo": "saida", "valor_reais": 40, "descricao": "farinha", "data": "2026-11-23", '
                                           '"falta_perguntar": "E quanto foram os ovos?"}')]),
                     Resposta("OK", []))
    hist = []
    r = agente.responder(hist, "vendi 3 bolos por 90, gastei 40 de farinha ontem e comprei ovos", CTX)
    assert len(chamadas) == 2
    assert r == ("✅ Entrada de *R$ 90,00*: 3 bolos\n✅ Saída de *R$ 40,00*: farinha (ontem)\n"
                 "E quanto foram os ovos?")
    assert hist[-1] == {"role": "assistant", "content": r} and len(banco) == 2
    assert agente.resposta_valida(r)


def test_ia_que_anota_um_por_vez_nao_perde_nenhum(banco, monkeypatch):
    """Bug achado no teste real (passo 4): o gpt-oss anota um item por volta; a resposta pronta saia na 1a volta."""
    _fila(monkeypatch, Resposta("", [_reg("t1", 15, "5 brigadeiros")]), Resposta("", [_reg("t2", 120, "2 tortas")]),
          Resposta("", [Chamada("t3", "registrar_lancamento", '{"tipo": "saida", "valor_reais": 25, "descricao": "embalagem"}')]),
          Resposta("OK", []))
    r = agente.responder([], "vendi 5 brigadeiros por 15, 2 tortas por 120 e comprei embalagem por 25", CTX)
    assert len(banco) == 3 and r.count("✅") == 3 and "R$ 120,00" in r and "R$ 25,00" in r


def test_resposta_final_quebrada_nao_estraga_a_confirmacao(banco, monkeypatch):
    _fila(monkeypatch, Resposta("", [_reg("t1", 90, "3 bolos")]), Resposta("*Entrada *    ? ?  ... ...", []))
    assert agente.responder([], "vendi 3 bolos por 90", CTX) == "✅ Entrada de *R$ 90,00*: 3 bolos"


def test_pergunta_da_ia_no_final_e_aproveitada(banco, monkeypatch):
    _fila(monkeypatch, Resposta("", [_reg("t1", 90, "3 bolos")]),
          Resposta("✅ Entrada de R$ 90,00: 3 bolos\nE a farinha, quanto foi?", []))
    assert agente.responder([], "vendi 3 bolos por 90 e comprei farinha", CTX) == (
        "✅ Entrada de *R$ 90,00*: 3 bolos\nE a farinha, quanto foi?")


def test_com_erro_numa_ferramenta_a_ia_responde(banco, monkeypatch):
    fila = [Resposta("", [Chamada("t1", "registrar_lancamento", '{"tipo": "entrada", "valor_reais": 0, "descricao": "x"}')]),
            Resposta("Qual foi o valor?", [])]
    monkeypatch.setattr(agente, "_chamar", lambda s, h, temperatura=0.2: fila.pop(0))
    assert agente.responder([], "vendi bolo", CTX) == "Qual foi o valor?"


def test_resposta_rapida_pode_ser_desligada(banco, monkeypatch):
    monkeypatch.setenv("RESPOSTA_RAPIDA", "0")
    fila = [Resposta("", [Chamada("t1", "registrar_lancamento", '{"tipo": "entrada", "valor_reais": 9, "descricao": "x"}')]),
            Resposta("Anotado ✅", [])]  # desligada: vale o texto da IA
    monkeypatch.setattr(agente, "_chamar", lambda s, h, temperatura=0.2: fila.pop(0))
    assert agente.responder([], "vendi", CTX) == "Anotado ✅"


def test_resumo_nunca_e_resposta_pronta(banco, monkeypatch):
    fila = [Resposta("", [Chamada("t1", "resumo", '{"periodo": "mes"}')]), Resposta("Entradas: R$ 0,00", [])]
    monkeypatch.setattr(agente, "_chamar", lambda s, h, temperatura=0.2: fila.pop(0))
    assert agente.responder([], "como to?", CTX) == "Entradas: R$ 0,00"


@pytest.mark.parametrize("lixo", ["*Entrada *    ? ?  ... ...", "*Entrada* 60 – 2 bol ... (data 23/11) ✅"])
def test_lixo_visto_nos_testes_reais_e_barrado(lixo):
    assert not agente.resposta_valida(lixo)


def test_schemas_validos_e_todas_as_ferramentas_registradas():
    from assistente.ferramentas import FUNCOES, SCHEMAS
    assert {s["name"] for s in SCHEMAS} == set(FUNCOES)
    for s in SCHEMAS:
        assert s["input_schema"]["type"] == "object" and len(s["description"]) < 600


# ---------- modo economico do Groq ----------

@pytest.mark.parametrize("texto,grupo", [
    ("a Carla encomendou um bolo pra sábado e pagou 50 de sinal", "registrar_encomenda"),
    ("quem tá me devendo?", "listar_encomendas"),
    ("paguei a conta de luz", "pagar_conta"),
    ("o leite condensado subiu pra 8,50", "atualizar_ingrediente"),
    ("por quanto vendo o brigadeiro pra ter 40% de margem?", "sugerir_preco"),
])
def test_groq_recebe_o_grupo_certo(texto, grupo):
    nomes = agente.ferramentas_para([{"role": "user", "content": texto}])
    assert grupo in nomes and "registrar_lancamento" in nomes


def test_groq_mensagem_simples_vai_so_com_o_basico():
    nomes = agente.ferramentas_para([{"role": "user", "content": "vendi 3 bolos por 90"}])
    assert nomes == agente.NUCLEO


def test_groq_continua_com_o_grupo_usado_na_conversa():
    hist = [{"role": "user", "content": "quanto custa fazer o brigadeiro?"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "1", "type": "function",
                                                                  "function": {"name": "custo_unitario", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "1", "content": "{}"},
            {"role": "assistant", "content": "R$ 2,00"},
            {"role": "user", "content": "e se eu colocar 50%?"}]
    assert "sugerir_preco" in agente.ferramentas_para(hist)


def test_todas_as_ferramentas_estao_em_algum_grupo():
    from assistente.ferramentas import FUNCOES
    todas = set(agente.NUCLEO).union(*(g for _, g in agente.GRUPOS.values()))
    assert todas == set(FUNCOES)


def test_repeticao_e_barrada():
    t = "✅ Produto *brigadeiro* salvo: custo R$ 2,00, preço R$ 4,00, margem 50 %."
    assert not agente.resposta_valida(t + t)
    assert agente.resposta_valida(t)
    assert agente.resposta_valida("✅ Entrada de *R$ 90,00*: 3 bolos\n✅ Entrada de *R$ 60,00*: 2 bolos (ontem)")


def test_salvar_produto_tem_confirmacao_e_avisa_margem_baixa(banco):
    r = ex("salvar_produto", nome="brigadeiro", custo_reais=2, preco_reais=4)
    assert r["confirmacao"] == "✅ brigadeiro salvo: custa R$ 2,00, vende a R$ 4,00, lucro de *R$ 2,00* por unidade (margem 50%)."
    assert "Margem baixa" in ex("salvar_produto", nome="bolo", custo_reais=9, preco_reais=10)["confirmacao"]


def test_apagar_diz_o_que_apagou(banco):
    mid = reg("entrada", 90, "3 bolos")["id"]
    r = ex("apagar_lancamento", id=mid, era="3 bolos")
    assert r["confirmacao"] == "🗑️ Apaguei: Entrada de *R$ 90,00*: 3 bolos" and r["ok"]
    assert "erro" in ex("apagar_lancamento", id=mid, era="3 bolos")


def test_prompt_tem_o_basico_certo_do_mei():
    from assistente.prompt import FIXO
    assert "valor FIXO por mês" in FIXO and "31 de maio" in FIXO and "NUNCA invente valor" in FIXO


def test_resumo_de_ano_antigo_responde_zero_sem_erro(banco):
    r = ex("resumo", data_inicio="2019-01-01", data_fim="2019-12-31")
    assert r["entradas"] == "R$ 0,00" and r["qtd_lancamentos"] == 0
    assert "erro" in ex("registrar_lancamento", tipo="entrada", valor_reais=10, descricao="x", data="2019-05-01")


def test_lixo_com_caractere_invisivel_e_barrado():
    assert not agente.resposta_valida("Nenhum registro de encomenda aberta *​*​*​* ​? (  ).Nenhum cliente.")
    assert agente.limpar_formatacao("Oi​ Ana") == "Oi Ana"


def test_listas_de_contas_e_encomendas_saem_prontas(banco):
    assert "Ninguém te devendo" in ex("listar_encomendas")["confirmacao"]
    ex("registrar_encomenda", cliente="Carla", descricao="torta", valor_total_reais=150, sinal_reais=60,
       data_entrega="2026-11-28")
    ex("registrar_encomenda", cliente="Maria", descricao="2 bolos de pote", valor_total_reais=24, data_entrega="2026-11-20")
    txt = ex("listar_encomendas")["confirmacao"]
    assert "- Carla: torta (sáb 28/11), falta *R$ 90,00*" in txt and "⚠️" in txt and "Total a receber: *R$ 114,00*" in txt
    assert "Contas fixas" not in ex("contas_do_mes")["confirmacao"]
    luz = ex("cadastrar_conta", nome="Luz", dia_vencimento=10, valor_reais=180)["id"]
    ex("cadastrar_conta", nome="Internet", dia_vencimento=30, valor_reais=100)
    ex("pagar_conta", id=luz, valor_reais=176)
    txt = ex("contas_do_mes")["confirmacao"]
    assert "- Luz: R$ 176,00, vence ter 10/11 ✅" in txt and "Falta pagar: *R$ 100,00*" in txt
    assert agente.resposta_valida(txt)


def test_pergunta_de_lista_vira_resposta_pronta_mesmo_se_a_ia_se_enrolar(banco, monkeypatch):
    ex("cadastrar_conta", nome="Luz", dia_vencimento=10, valor_reais=180)
    _fila(monkeypatch, Resposta("", [Chamada("t1", "contas_do_mes", "{}")]), Resposta("*​*​* ? ( )", []))
    r = agente.responder([], "o que falta pagar esse mês?", CTX)
    assert r.startswith("*Contas de 11/2026*") and "Falta pagar: *R$ 180,00*" in r


def test_conta_cadastrada_depois_do_vencimento_nao_aparece_atrasada(banco):
    banco.criada_em = "2026-11-24T15:00:00+00:00"  # cadastrou hoje (24/11)
    ex("cadastrar_conta", nome="Luz", dia_vencimento=10, valor_reais=180)
    ex("cadastrar_conta", nome="Internet", dia_vencimento=30, valor_reais=100)
    s = ex("contas_do_mes")
    situ = {c["nome"]: c for c in s["contas"]}
    assert situ["Luz"]["situacao"] == "começa no mês que vem" and situ["Luz"]["vence"] == "qui 10/12"
    assert situ["Internet"]["situacao"] == "a pagar" and s["total_pendente"] == "R$ 100,00"
    assert "atrasada" not in s["confirmacao"]


def test_prompt_traz_os_dias_da_semana_calculados():
    from assistente.prompt import montar_prompt
    p = montar_prompt(CTX)
    assert "Próximos dias:" in p and all(d in p for d in ("sábado", "domingo", "segunda")) and "NUNCA peça pra ela escrever data" in p


def test_lista_pronta_nao_emenda_pergunta_velha_da_ia(banco, monkeypatch):
    _fila(monkeypatch, Resposta("", [Chamada("t1", "listar_encomendas", "{}")]),
          Resposta("Qual a data de entrega no formato AAAA-MM-DD?", []))
    assert agente.responder([], "quem tá me devendo?", CTX) == "Ninguém te devendo agora ✅"


def test_prompt_recusa_em_portugues_e_sem_apagar_em_massa():
    from assistente.prompt import FIXO
    assert "SEMPRE em português" in FIXO and "Apagar tudo ou vários" in FIXO


def test_ficha_tecnica_mostra_os_precos_usados(banco):
    r = ex("custo_receita", ingredientes=BRIGADEIRO, rendimento=25, embalagem_por_unidade_reais=0.15,
           salvar_como="brigadeiro gourmet", preco_venda_reais=2.5)
    txt = r["confirmacao"]
    assert "- leite condensado: R$ 7,00" in txt  # ela deu o custo do que usou: so o valor
    assert "Custo por unidade: *R$ 0,52* (R$ 0,37 de receita + R$ 0,15 de embalagem)" in txt
    assert "margem 79,2%" in txt and "Confere os preços" in txt
    assert agente.resposta_valida(txt)


def test_corrigir_nao_mexe_no_lancamento_errado(banco):
    """Bug real (26/11): 'errei, a embalagem foi 30' e o modelo usou o id do ultimo lancamento (mercado R$ 200)."""
    emb = reg("saida", 25, "embalagens", "embalagem")["id"]
    merc = reg("saida", 200, "mercado de casa", "pessoal")["id"]
    r = ex("corrigir_lancamento", id=merc, era="embalagem", valor_reais=30, descricao="embalagem")
    assert "erro" in r and "mercado de casa" in r["erro"]
    assert ex("corrigir_lancamento", id=merc, valor_reais=30).get("erro")          # sem 'era' tambem nao
    r = ex("corrigir_lancamento", id=emb, era="embalagem", valor_reais=30)
    assert r["ok"] and r["valor"] == "R$ 30,00" and "era embalagens R$ 25,00" in r["confirmacao"]
    assert ex("listar_lancamentos", busca="mercado")["lancamentos"][0]["valor"] == "R$ 200,00"


def test_era_aceita_valor_ou_categoria(banco):
    mid = reg("saida", 40, "farinha", "ingredientes")["id"]
    assert ex("corrigir_lancamento", id=mid, era="os 40 reais", valor_reais=45)["ok"]
    assert ex("corrigir_lancamento", id=mid, era="ingredientes", valor_reais=50)["ok"]
    assert "erro" in ex("apagar_lancamento", id=mid, era="bolo de pote")
    assert ex("apagar_lancamento", id=mid, era="Farinhas")["ok"]


def test_resposta_pronta_ignora_consulta_de_apoio():
    from assistente.agente import resposta_pronta
    busca = {"busca": "leite", "qtd": 1, "lancamentos": [{"id": 74}]}
    corr = {"ok": True, "confirmacao": "Corrigido (era leite condensado R$ 8,00). ✅ Saída de *R$ 9,00*: leite condensado"}
    assert resposta_pronta([busca, corr], [], "✅ Saída de R$ 9,00").startswith("Corrigido (era leite")
    assert resposta_pronta([busca], [], "voce gastou R$ 8") is None          # so consulta: fala da IA
    assert resposta_pronta([{"erro": "x"}, corr], [], "") is None             # erro continua barrando


# ---------- tabela de precos (26/11) ----------

def test_tabela_de_precos_e_venda_pela_quantidade(banco):
    r = ex("salvar_precos", itens=[{"nome": "Torta de Nutella", "preco_reais": 185},
                                   {"nome": "Brigadeiro", "preco_reais": 4}, {"nome": "Bolo de pote", "preco_reais": 12}])
    assert r["ok"] and r["qtd"] == 3 and "Torta de Nutella: *R$ 185,00*" in r["confirmacao"]
    v = ex("registrar_venda", produto="tortas de nutella", quantidade=3)
    assert v["ok"] and v["valor"] == "R$ 555,00" and "(3 × R$ 185,00)" in v["confirmacao"]
    assert ex("resumo", periodo="mes")["entradas"] == "R$ 555,00"


def test_venda_com_valor_dela_vale_o_dela(banco):
    ex("salvar_precos", itens=[{"nome": "Torta de Nutella", "preco_reais": 185}])
    assert ex("registrar_venda", produto="torta de nutella", quantidade=3, valor_total_reais=500)["valor"] == "R$ 500,00"


def test_venda_ambigua_ou_fora_da_tabela_pergunta(banco):
    ex("salvar_precos", itens=[{"nome": "Torta de Nutella", "preco_reais": 185},
                               {"nome": "Torta de morango", "preco_reais": 150}])
    r = ex("registrar_venda", produto="torta", quantidade=2)
    assert "erro" in r and "Torta de Nutella" in r["erro"] and "Torta de morango" in r["erro"]
    assert "nao esta na tabela" in ex("registrar_venda", produto="coxinha", quantidade=2)["erro"]
    assert "erro" in ex("registrar_venda", produto="torta de nutella", quantidade=0)
    assert ex("resumo", periodo="mes")["entradas"] == "R$ 0,00"


def test_preco_novo_nao_apaga_custo(banco):
    ex("salvar_produto", nome="brigadeiro", custo_reais=2, preco_reais=4)
    r = ex("salvar_precos", itens=[{"nome": "Brigadeiro", "preco_reais": 5}])
    assert r["ok"]
    p = ex("listar_produtos")["produtos"][0]
    assert p["custo"] == "R$ 2,00" and p["preco"] == "R$ 5,00" and p["lucro_por_unidade"] == "R$ 3,00"
    so_preco = ex("salvar_produto", nome="bolo de pote", preco_reais=12)
    assert so_preco["ok"] and "tabela de preços" in so_preco["confirmacao"]


def test_ficha_tecnica_nao_apaga_preco_da_tabela(banco):
    """Caso real da Ana: brigadeiro ja na tabela a R$ 4; depois ela manda a receita (11,28 rende 25)."""
    ex("salvar_precos", itens=[{"nome": "brigadeiro", "preco_reais": 4}])
    r = ex("custo_receita", rendimento=25, salvar_como="brigadeiro", ingredientes=[
        {"nome": "leite condensado", "preco_pacote_reais": 5.89, "tamanho_pacote": 1, "quantidade_usada": 1},
        {"nome": "creme de leite", "preco_pacote_reais": 2.89, "tamanho_pacote": 1, "quantidade_usada": 1},
        {"nome": "cacau", "preco_pacote_reais": 2.50, "tamanho_pacote": 50, "quantidade_usada": 50}])
    assert "Receita inteira: R$ 11,28, rende 25" in r["confirmacao"]
    assert "Custo por unidade: *R$ 0,45*" in r["confirmacao"]
    assert "Vendendo a R$ 4,00" in r["confirmacao"]
    p = ex("listar_produtos")["produtos"][0]
    assert p["preco"] == "R$ 4,00" and p["custo"] == "R$ 0,45"


# ---------- custo real: caixa, mao de obra, lucro (26/11) ----------

ING_BRIG = [
    {"nome": "leite condensado", "preco_pacote_reais": 5.89, "tamanho_pacote": 1, "quantidade_usada": 1},
    {"nome": "creme de leite", "preco_pacote_reais": 2.89, "tamanho_pacote": 1, "quantidade_usada": 1},
    {"nome": "cacau", "preco_pacote_reais": 2.50, "tamanho_pacote": 50, "quantidade_usada": 50}]


def test_caixa_divide_pelas_unidades(banco):
    r = ex("custo_receita", ingredientes=ING_BRIG, rendimento=25,
           caixas=[{"nome": "caixa", "preco_reais": 3, "unidades": 9}])
    assert r["custo_por_unidade"] == "R$ 0,78"                      # 0,45 + 0,33
    assert "- Caixa (9 un. por R$ 3,00): R$ 0,33" in r["confirmacao"]


def test_mao_de_obra_por_hora(banco):
    r = ex("custo_receita", ingredientes=ING_BRIG, rendimento=25, mao_de_obra_por_hora_reais=15, horas=1.5)
    assert r["custo_por_unidade"] == "R$ 1,35"                      # 0,45 + 0,90
    assert "- Seu trabalho (1,5 h a R$ 15,00/h): R$ 0,90" in r["confirmacao"]


def test_mao_de_obra_por_unidade_e_percentual(banco):
    assert ex("custo_receita", ingredientes=ING_BRIG, rendimento=25, mao_de_obra_por_unidade_reais=0.5)["custo_por_unidade"] == "R$ 0,95"
    assert ex("custo_receita", ingredientes=ING_BRIG, rendimento=25, mao_de_obra_percentual=100)["custo_por_unidade"] == "R$ 0,90"


def test_mao_de_obra_uma_forma(banco):
    r = ex("custo_receita", ingredientes=ING_BRIG, rendimento=25, mao_de_obra_por_hora_reais=15, horas=1,
           mao_de_obra_por_unidade_reais=0.5)
    assert "erro" in r and "uma forma" in r["erro"]
    assert "erro" in ex("custo_receita", ingredientes=ING_BRIG, rendimento=25, mao_de_obra_por_hora_reais=15)  # sem horas


def test_ficha_completa_mostra_o_que_sobra(banco):
    ex("salvar_precos", itens=[{"nome": "brigadeiro", "preco_reais": 4}])
    r = ex("custo_receita", ingredientes=ING_BRIG, rendimento=25, salvar_como="brigadeiro", embalagem_por_unidade_reais=0.10,
           caixas=[{"nome": "caixa", "preco_reais": 3, "unidades": 9}], mao_de_obra_por_hora_reais=15, horas=1.5)
    assert "Custo real: *R$ 1,78*" in r["confirmacao"]                # 0,45 + 0,10 + 0,33 + 0,90
    assert "sobra *R$ 2,22* limpo por unidade" in r["confirmacao"]
    # ingrediente sobe: recalcula mantendo caixa e mao de obra
    a = ex("atualizar_ingrediente", nome="leite condensado", preco_pacote_reais=8.39)
    assert a["produtos_atualizados"][0]["custo_agora"] == "R$ 1,88"


def test_lucro_dos_produtos_ordena(banco):
    ex("salvar_produto", nome="brigadeiro", custo_reais=0.45, preco_reais=4)
    ex("salvar_produto", nome="torta de nutella", custo_reais=60, preco_reais=185)
    ex("salvar_produto", nome="bolo de pote", preco_reais=12)
    r = ex("lucro_dos_produtos")
    t = r["confirmacao"]
    assert r["somente_leitura"] and t.index("torta de nutella") < t.index("brigadeiro")
    assert "R$ 125,00" in t and "Sem custo ainda: bolo de pote" in t


def test_salvar_sem_custo_oferece_calcular(banco):
    assert "quanto você lucra" in ex("salvar_produto", nome="bolo de pote", preco_reais=12)["confirmacao"]
    r = ex("salvar_precos", itens=[{"nome": "a", "preco_reais": 1}, {"nome": "b", "preco_reais": 2}])
    assert r["confirmacao"].count("quanto você lucra") == 1
    assert "quanto você lucra" not in ex("salvar_produto", nome="c", custo_reais=1, preco_reais=3)["confirmacao"]
