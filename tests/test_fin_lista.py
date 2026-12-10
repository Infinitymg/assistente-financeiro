"""Lista de compras: anotar o que acabou, ver no mercado, riscar o que comprou."""
from assistente import agente
from assistente.ferramentas import Contexto, executar

CTX = Contexto("u1", "5534999990000")
OUTRA = Contexto("u2", "5534888880000")


def ex(_ferramenta, ctx=CTX, **args):
    return executar(_ferramenta, args, ctx)


def test_adiciona_varios_itens_de_uma_vez(banco):
    r = ex("adicionar_na_lista", itens=[{"nome": "leite condensado", "quantidade": "6 latas"},
                                        {"nome": "Creme de leite"}, {"nome": "granulado"}])
    assert r["ok"] and r["total"] == 3
    assert "leite condensado" in r["confirmacao"] and "3" in r["confirmacao"]


def test_item_repetido_nao_duplica_e_atualiza_quantidade(banco):
    ex("adicionar_na_lista", itens=[{"nome": "Leite Condensado", "quantidade": "2"}])
    r = ex("adicionar_na_lista", itens=[{"nome": "leite condensado", "quantidade": "6 latas"}])
    assert r["total"] == 1
    itens = ex("ver_lista")["itens"]
    assert itens == [{"nome": "leite condensado", "quantidade": "6 latas"}]


def test_ver_lista_mostra_itens_e_quantidade(banco):
    ex("adicionar_na_lista", itens=[{"nome": "farinha", "quantidade": "2 kg"}, {"nome": "ovos"}])
    r = ex("ver_lista")
    assert r["somente_leitura"]
    assert "farinha (2 kg)" in r["confirmacao"] and "ovos" in r["confirmacao"]


def test_lista_vazia_explica_como_usar(banco):
    r = ex("ver_lista")
    assert r["itens"] == [] and "vazia" in r["confirmacao"].lower()


def test_riscar_tira_o_item_sem_acento_nem_maiuscula(banco):
    ex("adicionar_na_lista", itens=[{"nome": "açúcar"}, {"nome": "ovos"}])
    r = ex("tirar_da_lista", itens=["Acucar"])
    assert r["ok"] and r["tirados"] == ["açúcar"]
    assert [i["nome"] for i in ex("ver_lista")["itens"]] == ["ovos"]


def test_riscar_por_parte_do_nome_quando_e_unico(banco):
    ex("adicionar_na_lista", itens=[{"nome": "leite condensado"}, {"nome": "ovos"}])
    r = ex("tirar_da_lista", itens=["leite"])
    assert r["tirados"] == ["leite condensado"]


def test_riscar_ambiguo_nao_tira_e_pergunta(banco):
    ex("adicionar_na_lista", itens=[{"nome": "leite condensado"}, {"nome": "leite em pó"}])
    r = ex("tirar_da_lista", itens=["leite"])
    assert r["tirados"] == [] and r["ambiguos"] == {"leite": ["leite condensado", "leite em pó"]}
    assert len(ex("ver_lista")["itens"]) == 2


def test_riscar_item_que_nao_esta_na_lista_avisa(banco):
    ex("adicionar_na_lista", itens=[{"nome": "ovos"}])
    r = ex("tirar_da_lista", itens=["chocolate"])
    assert r["nao_achados"] == ["chocolate"] and r["tirados"] == []


def test_riscar_o_ultimo_avisa_que_acabou(banco):
    ex("adicionar_na_lista", itens=[{"nome": "ovos"}])
    r = ex("tirar_da_lista", itens=["ovos"])
    assert "tudo comprado" in r["confirmacao"].lower()


def test_limpar_lista(banco):
    ex("adicionar_na_lista", itens=[{"nome": "ovos"}, {"nome": "farinha"}])
    r = ex("limpar_lista")
    assert r["ok"] and r["apagados"] == 2 and ex("ver_lista")["itens"] == []


def test_cada_usuaria_ve_so_a_propria_lista(banco):
    ex("adicionar_na_lista", itens=[{"nome": "ovos"}])
    assert ex("ver_lista", ctx=OUTRA)["itens"] == []
    ex("limpar_lista", ctx=OUTRA)
    assert len(ex("ver_lista")["itens"]) == 1


def test_nomes_compridos_e_lista_gigante_sao_limitados(banco):
    r = ex("adicionar_na_lista", itens=[{"nome": "x" * 200, "quantidade": "y" * 100}])
    item = ex("ver_lista")["itens"][0]
    assert len(item["nome"]) <= 60 and len(item["quantidade"]) <= 30
    r = ex("adicionar_na_lista", itens=[{"nome": f"item {i}"} for i in range(200)])
    assert r.get("erro") or len(ex("ver_lista")["itens"]) <= 80


def test_item_sem_nome_e_ignorado(banco):
    r = ex("adicionar_na_lista", itens=[{"nome": "  "}, {"quantidade": "2"}])
    assert r.get("erro")


def test_groq_recebe_ferramentas_da_lista_quando_ela_fala_de_mercado():
    nomes = agente.ferramentas_para([{"role": "user", "content": "anota na lista do mercado: ovos"}])
    assert {"adicionar_na_lista", "ver_lista", "tirar_da_lista", "limpar_lista"} <= nomes
    nomes = agente.ferramentas_para([{"role": "user", "content": "acabou o leite condensado"}])
    assert "adicionar_na_lista" in nomes
