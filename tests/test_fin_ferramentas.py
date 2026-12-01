"""Ferramentas com banco falso em memoria (sem rede)."""
from datetime import date

import pytest

from assistente import db, ferramentas
from assistente.ferramentas import Contexto, executar

HOJE = date(2026, 11, 24)  # terca
CTX = Contexto("u1", "5534999990000")


# o banco falso (fixture `banco`) fica em tests/conftest.py


def reg(tipo, valor, desc="x", cat=None, data=None, ctx=CTX):
    return executar("registrar_lancamento", {"tipo": tipo, "valor_reais": valor, "descricao": desc,
                                             **({"categoria": cat} if cat else {}), **({"data": data} if data else {})}, ctx)


def test_registra_entrada_e_saida(banco):
    r = reg("entrada", 90, "3 bolos", "Vendas")
    assert r["ok"] and r["valor"] == "R$ 90,00" and r["categoria"] == "vendas" and r["data"] == "24/11"
    assert reg("saida", "40,50", "farinha")["valor"] == "R$ 40,50"
    assert len(banco) == 2


@pytest.mark.parametrize("args", [
    {"tipo": "troca", "valor_reais": 10, "descricao": "x"},
    {"tipo": "saida", "valor_reais": 0, "descricao": "x"},
    {"tipo": "saida", "valor_reais": 10, "descricao": "  "},
    {"tipo": "saida", "valor_reais": 10, "descricao": "x", "data": "2026-11-30"},   # futuro
    {"tipo": "saida", "valor_reais": 10, "descricao": "x", "data": "2020-01-01"},   # antiga demais
    {"tipo": "saida", "valor_reais": 10, "descricao": "x", "data": "ontem"},
])
def test_registro_invalido_nao_grava(banco, args):
    assert "erro" in executar("registrar_lancamento", args, CTX)
    assert banco == []


def test_resumo_separa_pessoal_e_agrupa_categorias(banco):
    reg("entrada", 300, "bolos", "vendas")
    reg("saida", 100, "farinha", "ingredientes")
    reg("saida", 50, "ovos", "ingredientes")
    reg("saida", 20, "caixas")
    reg("saida", 80, "mercado de casa", "pessoal")
    reg("entrada", 1000, "salario", "pessoal")  # fora da conta do negocio
    r = executar("resumo", {"periodo": "mes"}, CTX)
    assert (r["entradas"], r["saidas"], r["sobrou"], r["retiradas_pessoais"]) == (
        "R$ 300,00", "R$ 170,00", "R$ 130,00", "R$ 80,00")
    assert r["saidas_por_categoria"][0] == {"categoria": "ingredientes", "total": "R$ 150,00"}
    assert {"categoria": "sem categoria", "total": "R$ 20,00"} in r["saidas_por_categoria"]
    assert r["periodo"] == "01/11 a 24/11"


def test_periodos_hoje_semana_mes_passado(banco):
    reg("entrada", 10, "hoje")
    reg("entrada", 20, "segunda", data="2026-11-23")      # mesma semana
    reg("entrada", 40, "semana passada", data="2026-11-20")
    reg("entrada", 80, "mes passado", data="2026-10-31")
    assert executar("resumo", {"periodo": "hoje"}, CTX)["entradas"] == "R$ 10,00"
    assert executar("resumo", {"periodo": "semana"}, CTX)["entradas"] == "R$ 30,00"
    assert executar("resumo", {"periodo": "mes"}, CTX)["entradas"] == "R$ 70,00"
    mp = executar("resumo", {"periodo": "mes_passado"}, CTX)
    assert mp["entradas"] == "R$ 80,00" and mp["periodo"] == "01/10 a 31/10"
    assert "erro" in executar("resumo", {"periodo": "decada"}, CTX)


def test_apagar_so_o_proprio_e_some_do_resumo(banco):
    r = reg("saida", 50, "erro de digitacao")
    outra = Contexto("u2", "5534988887777")
    assert "erro" in executar("apagar_lancamento", {"id": r["id"]}, outra)
    assert executar("apagar_lancamento", {"id": r["id"], "era": "erro de digitacao"}, CTX)["ok"]
    assert "erro" in executar("apagar_lancamento", {"id": r["id"], "era": "erro de digitacao"}, CTX)
    assert executar("resumo", {"periodo": "mes"}, CTX)["saidas"] == "R$ 0,00"
    assert "erro" in executar("apagar_lancamento", {"id": "abc"}, CTX)


def test_dados_de_uma_pessoa_nao_aparecem_pra_outra(banco):
    reg("entrada", 500, "venda")
    outra = Contexto("u2", "5534988887777")
    assert executar("resumo", {"periodo": "mes"}, outra)["entradas"] == "R$ 0,00"
    assert executar("listar_lancamentos", {}, outra)["lancamentos"] == []


def test_listar_ultimos_traz_ids(banco):
    reg("saida", 10, "a")
    reg("saida", 20, "b")
    itens = executar("listar_lancamentos", {"periodo": "ultimos"}, CTX)["lancamentos"]
    assert [i["descricao"] for i in itens] == ["b", "a"] and itens[0]["id"] == 2


def test_produto_calcula_lucro_e_margem(banco):
    r = executar("salvar_produto", {"nome": "Bolo de cenoura", "custo_reais": 12, "preco_reais": 30}, CTX)
    assert r["lucro_por_unidade"] == "R$ 18,00" and r["margem_percentual"] == 60.0
    sem_preco = executar("salvar_produto", {"nome": "Brigadeiro", "custo_reais": 1.5}, CTX)
    assert sem_preco["preco"] is None and "margem_percentual" not in sem_preco
    assert len(executar("listar_produtos", {}, CTX)["produtos"]) == 2
    assert "erro" in executar("salvar_produto", {"nome": "", "custo_reais": 5}, CTX)


def test_sugerir_preco(banco):
    r = executar("sugerir_preco", {"custo_reais": 12, "margem_percentual": 40}, CTX)
    assert r["preco_sugerido"] == "R$ 20,00" and r["lucro_por_unidade"] == "R$ 8,00"
    assert "erro" in executar("sugerir_preco", {"custo_reais": 12, "margem_percentual": 100}, CTX)
    assert "erro" in executar("sugerir_preco", {"custo_reais": 12, "margem_percentual": 60, "taxa_percentual": 35}, CTX)
    assert "erro" in executar("sugerir_preco", {"custo_reais": 0, "margem_percentual": 30}, CTX)


def test_argumento_invalido_nao_derruba(banco):
    assert "erro" in executar("registrar_lancamento", {"tipo": "saida"}, CTX)
    assert "erro" in executar("nao_existe", {}, CTX)


def test_sugerir_preco_com_taxa_do_ifood(banco):
    r = executar("sugerir_preco", {"custo_reais": 10, "margem_percentual": 50, "taxa_percentual": 20}, CTX)
    assert r["preco_sugerido"] == "R$ 33,33" and r["taxa_em_reais"] == "R$ 6,67" and r["lucro_por_unidade"] == "R$ 16,66"  # 33,33 - 6,67 de taxa - 10,00 de custo


def test_custo_unitario_da_receita(banco):
    assert executar("custo_unitario", {"custo_total_reais": 60, "quantidade": 30}, CTX)["custo_por_unidade"] == "R$ 2,00"
    assert executar("custo_unitario", {"custo_total_reais": 50, "quantidade": 3}, CTX)["custo_por_unidade"] == "R$ 16,67"
    assert "erro" in executar("custo_unitario", {"custo_total_reais": 50, "quantidade": 0}, CTX)
    assert "erro" in executar("custo_unitario", {"custo_total_reais": 0, "quantidade": 5}, CTX)


@pytest.fixture
def banco_corrigir(banco, monkeypatch):
    def atualizar(uid, mid, campos):
        for m in banco:
            if m["id"] == mid and m["usuario_id"] == uid and not m["apagado"]:
                m.update(campos)
                return m
        return None
    monkeypatch.setattr(db, "atualizar_movimento", atualizar)
    return banco


def test_corrigir_muda_so_o_valor(banco_corrigir):
    mid = reg("entrada", 90, "3 bolos", "vendas")["id"]
    r = executar("corrigir_lancamento", {"id": mid, "era": "3 bolos", "valor_reais": 80}, CTX)
    assert r["ok"] and r["valor"] == "R$ 80,00" and r["descricao"] == "3 bolos"
    assert len(banco_corrigir) == 1
    assert executar("resumo", {"periodo": "mes"}, CTX)["entradas"] == "R$ 80,00"


def test_corrigir_data_e_categoria(banco_corrigir):
    mid = reg("saida", 40, "farinha")["id"]
    r = executar("corrigir_lancamento", {"id": mid, "era": "farinha", "data": "2026-11-23", "categoria": "Ingredientes"}, CTX)
    assert r["data"] == "23/11" and r["categoria"] == "ingredientes"


@pytest.mark.parametrize("args", [
    {"id": 1},                                  # nada pra mudar
    {"id": 1, "valor_reais": 0},
    {"id": 1, "data": "2026-12-01"},            # futuro
    {"id": 1, "tipo": "troca"},
    {"id": "abc", "valor_reais": 10},
])
def test_corrigir_invalido_nao_muda(banco_corrigir, args):
    reg("entrada", 90, "3 bolos")
    assert "erro" in executar("corrigir_lancamento", args, CTX)
    assert banco_corrigir[0]["valor_centavos"] == 9000 and banco_corrigir[0]["data"] == "2026-11-24"


def test_corrigir_de_outra_pessoa_nao_acha(banco_corrigir):
    mid = reg("entrada", 90, "3 bolos")["id"]
    outra = Contexto("u2", "5534888880000")
    assert "erro" in executar("corrigir_lancamento", {"id": mid, "valor_reais": 1}, outra)
    assert banco_corrigir[0]["valor_centavos"] == 9000
