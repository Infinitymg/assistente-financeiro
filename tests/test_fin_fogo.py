"""Teste de fogo sem IA: entradas aleatorias aos milhares, datas limite, centavos e mensagens ao mesmo tempo."""
import hashlib
import hmac
import json
import random
import threading
import time
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from assistente import agente, db, ferramentas, historico, mensageria, servidor
from assistente.dinheiro import para_centavos, reais
from assistente.ferramentas import FUNCOES, SCHEMAS, Contexto, executar

CTX = Contexto("u1", "5534999990000")
QUALQUER = st.one_of(st.none(), st.booleans(), st.integers(-10**12, 10**12), st.floats(allow_nan=True),
                     st.text(max_size=300), st.lists(st.integers(), max_size=5),
                     st.dictionaries(st.text(max_size=10), st.integers(), max_size=3),
                     st.sampled_from(["2026-02-29", "2026-11-31", "9999-12-31", "0001-01-01", "hoje", "R$ 1.234,56",
                                      "1e309", "-0", "NaN", "Infinity", "../../etc", "'; drop table x;--"]))
CAMPOS = sorted({k for s in SCHEMAS for k in s["input_schema"]["properties"]} | {"id", "lixo", "__class__"})
seguro = settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])


@seguro
@given(nome=st.sampled_from(sorted(FUNCOES)), args=st.dictionaries(st.sampled_from(CAMPOS), QUALQUER, max_size=7))
def test_nenhuma_ferramenta_quebra_com_lixo(banco, nome, args):
    """Seja o que for que a IA mandar, a ferramenta devolve um dict (erro ou ok) e nunca derruba o assistente."""
    r = executar(nome, args, CTX)
    assert isinstance(r, dict)
    json.dumps(r, ensure_ascii=False)  # tem que dar pra mandar de volta pra IA
    for m in banco:  # e nunca grava valor invalido
        assert 0 < m["valor_centavos"] <= 100_000_000 and m["tipo"] in ("entrada", "saida")


@seguro
@given(st.lists(st.integers(1, 5_000_00), min_size=1, max_size=300))
def test_soma_de_centavos_e_exata(banco, valores):
    banco.clear()
    for v in valores:
        assert executar("registrar_lancamento", {"tipo": "entrada", "valor_reais": str(Decimal(v) / 100).replace(".", ","),
                                                 "descricao": "x"}, CTX)["ok"]
    assert executar("resumo", {"periodo": "mes"}, CTX)["entradas"] == reais(sum(valores))


@given(st.integers(1, 100_000_000))
def test_reais_e_centavos_ida_e_volta(c):
    assert para_centavos(reais(c)) == c


@pytest.mark.parametrize("ano", [2026, 2027, 2028])
def test_todos_os_dias_de_3_anos(banco, monkeypatch, ano):
    """Todo dia do ano (bissexto, dia 1, dia 31, virada de ano): periodos validos e comparacao justa."""
    d = date(ano, 1, 1)
    while d.year == ano:
        monkeypatch.setattr(ferramentas, "_hoje", lambda ctx, d=d: d)
        for p in ferramentas.PERIODOS:
            ini, fim = ferramentas._periodo(p, d)
            assert ini <= fim <= d or p == "semana_passada"
            comp = ferramentas._periodo_de_comparacao(p, d)
            if comp:
                _, cini, cfim = comp
                assert cini <= cfim < ini
        if d.day in (1, 28, 29, 30, 31):
            r = executar("resumo", {"periodo": "mes"}, CTX)
            assert "erro" not in r and r["periodo"].startswith("01/")
            assert executar("contas_do_mes", {}, CTX)["ok"]
        d += timedelta(days=1)


def test_conta_dia_31_vence_no_ultimo_dia_de_cada_mes(banco, monkeypatch):
    executar("cadastrar_conta", {"nome": "Aluguel", "dia_vencimento": 31, "valor_reais": 500}, CTX)
    for mes, ultimo in [(2, 29), (4, 30), (12, 31)]:
        monkeypatch.setattr(ferramentas, "_hoje", lambda ctx, m=mes: date(2028, m, 1))
        assert executar("contas_do_mes", {}, CTX)["contas"][0]["vence"].endswith(f"{ultimo:02d}/{mes:02d}")


def test_teto_do_mei_vira_o_ano_sozinho(banco, monkeypatch):
    monkeypatch.setattr(ferramentas, "_hoje", lambda ctx: date(2026, 12, 31))
    assert executar("resumo", {"periodo": "ano"}, CTX)["mei"]["teto_do_ano"] == "R$ 81.000,00"
    monkeypatch.setattr(ferramentas, "_hoje", lambda ctx: date(2027, 1, 1))
    assert executar("resumo", {"periodo": "ano"}, CTX)["mei"]["teto_do_ano"] == "R$ 110.000,00"


@seguro
@given(st.text(max_size=2000))
def test_filtro_de_resposta_nunca_quebra(texto):
    agente.resposta_valida(agente.limpar_formatacao(texto))
    ferramentas.limpar_nome(texto)


def test_50_mensagens_ao_mesmo_tempo_da_mesma_pessoa(monkeypatch):
    """O WhatsApp pode entregar varias mensagens juntas: uma de cada vez, nada se perde nem se mistura."""
    guardado, dentro, max_dentro = [], [0], [0]
    monkeypatch.setattr(db, "garantir_usuario", lambda tel: {"id": "u-" + tel, "nome": None})
    monkeypatch.setattr(historico, "carregar", lambda uid: [m for u, m in guardado if u == uid])
    monkeypatch.setattr(historico, "salvar", lambda uid, novas: guardado.extend((uid, m) for m in novas))

    def responder(hist, texto, ctx):
        dentro[0] += 1
        max_dentro[0] = max(max_dentro[0], dentro[0])
        time.sleep(random.uniform(0, 0.01))
        hist += [{"role": "user", "content": texto}, {"role": "assistant", "content": "ok " + texto}]
        dentro[0] -= 1
        return "ok"
    monkeypatch.setattr(mensageria, "responder", responder)
    threads = [threading.Thread(target=mensageria.processar, args=("5534999990000", f"msg{i}")) for i in range(50)]
    threads += [threading.Thread(target=mensageria.processar, args=("5534888880000", f"outra{i}")) for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ana = [m["content"] for u, m in guardado if u == "u-5534999990000"]
    assert len(ana) == 100 and max_dentro[0] <= 2  # no maximo 1 por pessoa (2 pessoas)
    assert all(ana[i] == f"msg{ana[i][3:]}" and ana[i + 1] == "ok " + ana[i] for i in range(0, 100, 2))


@seguro
@given(st.binary(max_size=5000))
def test_webhook_com_lixo_assinado_nunca_da_500(monkeypatch, bruto):
    monkeypatch.setenv("META_APP_SECRET", "s")
    monkeypatch.setenv("NUMEROS_AUTORIZADOS", "5534999990000")
    monkeypatch.setattr(mensageria, "processar", lambda *a: "ok")
    monkeypatch.setattr(servidor, "enviar_texto", lambda *a: None)
    monkeypatch.setattr(db, "marcar_mensagem_processada", lambda w: True)
    c = TestClient(servidor.app, raise_server_exceptions=False)
    ass = "sha256=" + hmac.new(b"s", bruto, hashlib.sha256).hexdigest()
    assert c.post("/webhook", content=bruto, headers={"X-Hub-Signature-256": ass}).status_code in (200, 400)


@seguro
@given(st.recursive(st.one_of(st.none(), st.integers(), st.text(max_size=20)),
                    lambda f: st.one_of(st.lists(f, max_size=4), st.dictionaries(st.text(max_size=10), f, max_size=4)),
                    max_leaves=40))
def test_extrair_mensagens_com_json_esquisito(payload):
    try:
        servidor.extrair_mensagens(payload if isinstance(payload, dict) else {"entry": payload})
    except (AttributeError, TypeError):
        pytest.fail("payload esquisito derrubou o extrair_mensagens")
