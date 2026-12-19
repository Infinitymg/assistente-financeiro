"""Webhook com banco, IA, audio e envio falsos (sem rede)."""
import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from assistente import audio, db, mensageria, servidor
from assistente.agente import CotaEsgotada
from assistente.limite import LimitePorTelefone

SEGREDO = "segredo-de-teste"
ANA = "553499990000"  # chega sem o 9; a lista tem com o 9


def corpo_meta(texto="oi", tipo="text", wamid="wamid.1", telefone=ANA, midia=None):
    msg = {"from": telefone, "id": wamid, "type": tipo}
    if tipo == "text":
        msg["text"] = {"body": texto}
    if tipo == "audio":
        msg["audio"] = {"id": midia or "M1"}
    return {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "1234567890"}, "messages": [msg]}}]}]}


def postar(client, corpo: dict):
    bruto = json.dumps(corpo).encode()
    ass = "sha256=" + hmac.new(SEGREDO.encode(), bruto, hashlib.sha256).hexdigest()
    return client.post("/webhook", content=bruto, headers={"X-Hub-Signature-256": ass, "Content-Type": "application/json"})


@pytest.fixture
def amb(monkeypatch):
    monkeypatch.setenv("META_APP_SECRET", SEGREDO)
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "meu-token-bem-comprido-123")
    monkeypatch.setenv("NUMEROS_AUTORIZADOS", "5534999990000")
    enviados, vistos, chamadas = [], set(), []
    monkeypatch.setattr(servidor, "limite", LimitePorTelefone(maximo=3, janela_s=600))
    monkeypatch.setattr(db, "marcar_mensagem_processada", lambda w: (w not in vistos) and not vistos.add(w))
    monkeypatch.setattr(mensageria, "processar", lambda tel, txt: chamadas.append((tel, txt)) or f"resp:{txt}")
    monkeypatch.setattr(servidor, "enviar_texto", lambda pid, para, txt: enviados.append((pid, para, txt)))
    return TestClient(servidor.app), enviados, chamadas


def test_verificacao_e_assinatura(amb):
    client, enviados, _ = amb
    ok = client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "meu-token-bem-comprido-123", "hub.challenge": "123"})
    assert ok.status_code == 200 and ok.text == "123"
    assert client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "x", "hub.challenge": "1"}).status_code == 403
    assert client.post("/webhook", json=corpo_meta(), headers={"X-Hub-Signature-256": "sha256=errada"}).status_code == 403
    assert enviados == []


def test_texto_usa_numero_normalizado_e_responde_no_numero_original(amb):
    client, enviados, chamadas = amb
    assert postar(client, corpo_meta("vendi 3 bolos por 90")).status_code == 200
    assert chamadas == [("5534999990000", "vendi 3 bolos por 90")]
    assert enviados == [("1234567890", "5534999990000", "resp:vendi 3 bolos por 90")]  # responde com o 9


def test_numero_desconhecido_e_ignorado(amb):
    client, enviados, chamadas = amb
    postar(client, corpo_meta(telefone="5511988887777"))
    assert enviados == [] and chamadas == []


def test_sem_lista_de_autorizados_ninguem_passa(amb, monkeypatch):
    client, enviados, _ = amb
    monkeypatch.delenv("NUMEROS_AUTORIZADOS")
    postar(client, corpo_meta())
    assert enviados == []


def test_reenvio_da_meta_nao_responde_duas_vezes(amb):
    client, enviados, _ = amb
    postar(client, corpo_meta(wamid="w9"))
    postar(client, corpo_meta(wamid="w9"))
    assert len(enviados) == 1


def test_audio_e_transcrito_e_marcado(amb, monkeypatch):
    client, enviados, chamadas = amb
    monkeypatch.setattr(audio, "audio_para_texto", lambda mid: "vendi tres bolos por noventa reais" if mid == "M1" else "")
    postar(client, corpo_meta(tipo="audio", wamid="a1"))
    assert chamadas[0][1] == "[áudio transcrito] vendi tres bolos por noventa reais"
    monkeypatch.setattr(audio, "audio_para_texto", lambda mid: "")
    postar(client, corpo_meta(tipo="audio", wamid="a2"))
    assert enviados[-1][2] == servidor.ERRO_AUDIO and len(chamadas) == 1


def test_falha_no_audio_ou_no_agente_avisa_sem_quebrar(amb, monkeypatch):
    client, enviados, _ = amb

    def quebra(*a):
        raise RuntimeError("fora do ar")
    monkeypatch.setattr(audio, "audio_para_texto", quebra)
    postar(client, corpo_meta(tipo="audio", wamid="b1"))
    monkeypatch.setattr(mensageria, "processar", quebra)
    postar(client, corpo_meta("oi", wamid="b2"))
    assert [e[2] for e in enviados] == [servidor.ERRO_AUDIO, servidor.ERRO]


def test_outros_tipos_recebem_aviso(amb):
    client, enviados, _ = amb
    postar(client, corpo_meta(tipo="image", wamid="i1"))
    assert enviados[0][2] == servidor.SO_TEXTO


def test_limite_avisa_uma_vez_e_cala(amb):
    client, enviados, _ = amb
    for i in range(6):
        postar(client, corpo_meta(wamid=f"l{i}"))
    assert len(enviados) == 4 and enviados[3][2] == servidor.LIMITE_AVISO


def test_baixar_midia_so_manda_token_pra_servidor_da_meta(monkeypatch):
    monkeypatch.setenv("WHATSAPP_TOKEN", "tok")

    class R:
        def __init__(self, j=None, c=b""):
            self._j, self.content = j, c

        def raise_for_status(self): pass
        def json(self): return self._j

    visitados = []

    def get(url, **kw):
        visitados.append(url)
        if "graph.facebook.com" in url:
            return R({"url": "https://evil.example.com/x", "file_size": 10})
        return R(c=b"audio")
    monkeypatch.setattr(audio.httpx, "get", get)
    with pytest.raises(ValueError):
        audio.baixar_midia("M1")
    assert visitados == ["https://graph.facebook.com/v21.0/M1"]  # nao chegou a baixar do site estranho

    def get_ok(url, **kw):
        return R({"url": "https://lookaside.fbsbx.com/whatsapp_business/a?mid=1", "file_size": 10}) if "graph" in url else R(c=b"audio")
    monkeypatch.setattr(audio.httpx, "get", get_ok)
    assert audio.baixar_midia("M1") == b"audio"


def test_ia_sem_cota_avisa_com_mensagem_propria(amb, monkeypatch):
    client, enviados, _ = amb

    def sem_cota(*a):
        raise CotaEsgotada("sem cota")
    monkeypatch.setattr(mensageria, "processar", sem_cota)
    postar(client, corpo_meta("oi", wamid="c1"))
    assert enviados[-1][2] == servidor.OCUPADO


def _corpo_foto(wamid, legenda="brigadeiro"):
    corpo = corpo_meta(tipo="image", wamid=wamid)
    corpo["entry"][0]["changes"][0]["value"]["messages"][0]["image"] = {"id": "M9", "caption": legenda}
    return corpo


@pytest.fixture
def foto(amb, monkeypatch):
    from assistente import site, visao
    guardadas, vistas = [], {}
    monkeypatch.setattr(audio, "baixar_imagem", lambda mid: (b"\xff\xd8" + mid.encode(), "image/jpeg"))
    monkeypatch.setattr(db, "garantir_usuario", lambda tel: {"id": "ana"})
    monkeypatch.setattr(site, "guardar_foto", lambda uid, c, m: guardadas.append((uid, m)) or "fotos/x.jpg")
    monkeypatch.setattr(db, "imagem_ja_vista", lambda uid, h: vistas.get(h) or vistas.setdefault(h, None) or
                        (vistas.__setitem__(h, "2026-11-26T10:00:00+00:00") or None))
    leitura = {"dados": {"tipo": "foto_produto"}}
    monkeypatch.setattr(visao, "ler_imagem", lambda c, m: leitura["dados"])
    return amb, guardadas, leitura


def test_foto_de_doce_da_dona_vira_pendente(foto, monkeypatch):
    (client, enviados, chamadas), guardadas, _ = foto
    monkeypatch.setenv("SITE_TELEFONE", "5534999990000")
    postar(client, _corpo_foto("f1"))
    assert guardadas == [("ana", "image/jpeg")] and chamadas[-1][1] == "[foto recebida] brigadeiro"


def test_nota_vira_texto_lido_e_repetida_avisa(foto):
    (client, enviados, chamadas), guardadas, leitura = foto
    leitura["dados"] = {"tipo": "nota_compra", "valor_reais": 87.4, "estabelecimento": "Atacadão"}
    postar(client, _corpo_foto("n1", legenda="compras"))
    assert chamadas[-1][1].startswith("[foto lida: nota/cupom de compra] total R$ 87,40; loja: Atacadão")
    assert "ATENÇÃO" not in chamadas[-1][1] and guardadas == []
    postar(client, _corpo_foto("n2", legenda="compras"))
    assert "ATENÇÃO: essa mesma imagem já foi mandada em 26/11" in chamadas[-1][1]


def test_foto_que_nao_da_pra_ler_avisa(foto, monkeypatch):
    (client, enviados, chamadas), _, _ = foto
    from assistente import visao
    def quebra(c, m):
        raise visao.LeituraFalhou("x")
    monkeypatch.setattr(visao, "ler_imagem", quebra)
    postar(client, _corpo_foto("q1"))
    assert enviados[-1][2] == servidor.ERRO_FOTO


def test_aviso_de_tipo_nao_suportado_menciona_foto():
    assert "foto" in servidor.SO_TEXTO


def _corpo_nao_suportado(wamid, subtipo):
    # fotos mandadas juntas (album): a Meta avisa o album como "unsupported" e manda cada foto separada (19/12)
    msg = {"from": ANA, "id": wamid, "type": "unsupported", "unsupported": {"type": subtipo},
           "errors": [{"code": 131051, "title": "Message type unknown"}]}
    return {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "1234567890"}, "messages": [msg]}}]}]}


def test_aviso_de_album_nao_recebe_resposta(amb):
    client, enviados, chamadas = amb
    postar(client, _corpo_nao_suportado("alb1", "album"))
    assert enviados == [] and chamadas == []


def test_outro_tipo_nao_suportado_continua_avisando(amb):
    client, enviados, _ = amb
    postar(client, _corpo_nao_suportado("u2", "poll_creation"))
    assert [e[2] for e in enviados] == [servidor.SO_TEXTO]
