"""Avisos automaticos: lembrete de encomenda/conta pra amanha e resumo da semana no domingo."""
from datetime import date, datetime, timedelta, timezone

import pytest

from assistente import avisos, db, ferramentas
from assistente.ferramentas import Contexto, executar

ANA_TEL = "5534999990001"
SP = timezone(timedelta(hours=-3))


@pytest.fixture
def amb(banco, monkeypatch):
    monkeypatch.setenv("NUMEROS_AUTORIZADOS", ANA_TEL)
    monkeypatch.setattr(db, "garantir_usuario", lambda tel: db.obter_usuario("ana"))
    enviados = []
    return banco, enviados, lambda tel, texto: enviados.append((tel, texto))


CTX = Contexto("ana", ANA_TEL)


def ex(f, **a):
    return executar(f, a, CTX)


def as_19h(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, 19, 0, tzinfo=SP)


def test_lembrete_de_encomenda_e_conta_de_amanha(amb):
    banco, enviados, enviar = amb
    hoje = date(2026, 11, 24)                                      # HOJE do banco falso (terca)
    ex("registrar_encomenda", cliente="Carla", descricao="torta de nutella", valor_total_reais=185, sinal_reais=60,
       data_entrega="2026-11-25")
    ex("registrar_encomenda", cliente="Bia", descricao="bolo", valor_total_reais=80, data_entrega="2026-11-28")
    ex("cadastrar_conta", nome="Luz", dia_vencimento=25, valor_reais=180)
    texto = avisos.lembretes(CTX, hoje)
    assert texto.startswith("📌 *Lembrete pra amanhã (quarta 25/11)*")
    assert "- Entregar torta de nutella pra Carla, falta receber R$ 125,00" in texto
    assert "- Vence a conta Luz (R$ 180,00)" in texto and "Bia" not in texto


def test_sem_nada_amanha_nao_manda(amb):
    assert avisos.lembretes(CTX, date(2026, 11, 24)) is None


def test_resumo_da_semana_no_domingo(amb, monkeypatch):
    banco, enviados, enviar = amb
    domingo = date(2026, 11, 29)
    monkeypatch.setattr(ferramentas, "_hoje", lambda ctx: domingo)
    for d, v in (("2026-11-17", 100), ("2026-11-24", 300), ("2026-11-28", 200)):
        ex("registrar_lancamento", tipo="entrada", valor_reais=v, descricao="vendas", data=d)
    ex("registrar_lancamento", tipo="saida", valor_reais=120, descricao="farinha", categoria="ingredientes", data="2026-11-25")
    texto = avisos.semana(CTX, domingo)
    assert texto.startswith("📊 *Sua semana* (23/11 a 29/11)")
    assert "- Vendas: *R$ 500,00*" in texto and "- Gastos do negócio: R$ 120,00" in texto and "- Sobrou: *R$ 380,00*" in texto
    assert "Vendeu 400% a mais que a semana anterior" in texto and "Maior gasto: ingredientes" in texto


def test_semana_vazia_nao_manda(amb, monkeypatch):
    monkeypatch.setattr(ferramentas, "_hoje", lambda ctx: date(2026, 11, 29))
    assert avisos.semana(CTX, date(2026, 11, 29)) is None


def test_rodar_manda_uma_vez_so_com_janela_aberta(amb):
    banco, enviados, enviar = amb
    ex("registrar_encomenda", cliente="Carla", descricao="torta", valor_total_reais=150, data_entrega="2026-11-25")
    agora = as_19h(date(2026, 11, 24))
    db.atualizar_usuario("ana", {"ultima_msg_em": (agora - timedelta(hours=2)).isoformat()})
    avisos.rodar(agora, enviar)
    avisos.rodar(agora + timedelta(minutes=5), enviar)              # o loop roda de novo: nao repete
    assert len(enviados) == 1 and enviados[0][0] == ANA_TEL and "Carla" in enviados[0][1]


def test_fora_da_janela_fica_pendente_e_vai_na_proxima_resposta(amb):
    banco, enviados, enviar = amb
    ex("registrar_encomenda", cliente="Carla", descricao="torta", valor_total_reais=150, data_entrega="2026-11-25")
    agora = as_19h(date(2026, 11, 24))
    db.atualizar_usuario("ana", {"ultima_msg_em": (agora - timedelta(days=2)).isoformat()})
    banco.relogio = agora
    avisos.rodar(agora, enviar)
    assert enviados == []                                           # WhatsApp nao deixa mandar fora das 24h
    texto, ids = avisos.pendentes("ana", agora + timedelta(hours=1))
    assert "Carla" in texto and ids
    db.marcar_avisos_entregues("ana", ids)
    assert avisos.pendentes("ana", agora + timedelta(hours=2)) == ("", [])


def test_quem_desligou_os_avisos_nao_recebe(amb):
    banco, enviados, enviar = amb
    assert ex("configurar", avisos=False)["ok"]
    ex("registrar_encomenda", cliente="Carla", descricao="torta", valor_total_reais=150, data_entrega="2026-11-25")
    agora = as_19h(date(2026, 11, 24))
    db.atualizar_usuario("ana", {"ultima_msg_em": agora.isoformat()})
    avisos.rodar(agora, enviar)
    assert enviados == []


def test_fora_do_horario_nao_roda():
    assert avisos.hora_de_avisar(datetime(2026, 11, 24, 19, 5, tzinfo=SP))
    assert not avisos.hora_de_avisar(datetime(2026, 11, 24, 3, 0, tzinfo=SP))
    assert not avisos.hora_de_avisar(datetime(2026, 11, 24, 23, 30, tzinfo=SP))


def test_prompt_conta_os_avisos_recentes():
    from assistente.prompt import partes_do_prompt
    _, dia = partes_do_prompt(Contexto("ana", ANA_TEL, avisos_recentes=["📌 *Lembrete pra amanhã* - Entregar torta pra Carla"]))
    assert "Avisos automáticos que você mandou" in dia and "Entregar torta pra Carla" in dia
    _, dia = partes_do_prompt(Contexto("ana", ANA_TEL))
    assert "Avisos automáticos" not in dia


def test_aviso_pendente_vai_na_frente_da_resposta(amb):
    banco, _, _ = amb
    banco.relogio = datetime.now(timezone.utc)
    db.registrar_aviso("ana", "semana:2026-11-29", "📌 Lembrete X")
    assert avisos.entregar_junto("ana", "✅ anotado") == "📌 Lembrete X\n\n✅ anotado"
    assert avisos.entregar_junto("ana", "✅ de novo") == "✅ de novo"


def test_lembrete_velho_nao_vai(amb):
    banco, _, _ = amb
    agora = as_19h(date(2026, 11, 24))
    banco.relogio = agora
    db.registrar_aviso("ana", "lembrete:2026-11-24", "📌 torta de amanhã (25/11)")
    assert "torta" in avisos.pendentes("ana", agora + timedelta(days=1))[0]     # dia 25: ainda vale
    texto, ids = avisos.pendentes("ana", agora + timedelta(days=2))             # dia 26: passou
    assert texto == "" and ids                                                  # some sem mandar
