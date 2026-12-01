"""Correcoes achadas no mapa do codigo: ingrediente ambiguo, erro que diz o campo, embalagem da receita inteira."""
from assistente import db
from assistente.ferramentas import Contexto, executar

CTX = Contexto("u1", "5534999990000")


def ex(_ferramenta, ctx=CTX, **args):
    return executar(_ferramenta, args, ctx)


def _ficha(nome, ingredientes, rendimento=10):
    return ex("custo_receita", ingredientes=ingredientes, rendimento=rendimento, salvar_como=nome, preco_venda_reais=10)


LEITE_COND = {"nome": "leite condensado", "preco_pacote_reais": 7, "tamanho_pacote": 395, "quantidade_usada": 395}
CREME = {"nome": "creme de leite", "preco_pacote_reais": 4, "tamanho_pacote": 200, "quantidade_usada": 200}
NINHO = {"nome": "leite ninho", "preco_pacote_reais": 20, "tamanho_pacote": 400, "quantidade_usada": 100}


def _precos():
    return {i["nome"]: i["preco_pacote_centavos"]
            for p in db.listar_produtos(CTX.usuario_id) if p.get("receita") for i in p["receita"]["ingredientes"]}


def test_ingrediente_ambiguo_nao_muda_nada_e_pergunta_qual(banco):
    _ficha("brigadeiro", [LEITE_COND, NINHO])
    _ficha("torta", [CREME])
    antes = _precos()
    r = ex("atualizar_ingrediente", nome="leite", preco_pacote_reais=9)
    assert "erro" in r and "leite condensado" in r["erro"] and "creme de leite" in r["erro"]
    assert _precos() == antes


def test_nome_exato_vence_nome_parecido(banco):
    _ficha("brigadeiro", [LEITE_COND, NINHO])
    assert ex("atualizar_ingrediente", nome="leite condensado", preco_pacote_reais=9)["ok"]
    p = _precos()
    assert p["leite condensado"] == 900 and p["leite ninho"] == 2000


def test_nome_parcial_unico_ainda_funciona(banco):
    _ficha("brigadeiro", [LEITE_COND, NINHO])
    assert ex("atualizar_ingrediente", nome="ninho", preco_pacote_reais=25)["ok"]


def test_erro_de_argumento_diz_qual_campo_faltou(banco):
    r = ex("custo_receita", ingredientes=[LEITE_COND])
    assert "rendimento" in r["erro"]


def test_embalagem_da_receita_inteira_e_dividida_pelo_codigo(banco):
    # 7,00 de ingredientes / 10 = 0,70; embalagem 5,00 pra receita toda = 0,50 por unidade -> 1,20
    r = ex("custo_receita", ingredientes=[LEITE_COND], rendimento=10, embalagem_total_reais=5)
    assert r["custo_por_unidade"] == "R$ 1,20"
