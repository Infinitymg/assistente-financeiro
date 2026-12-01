"""Site vitrine: cardapio publico, ferramentas de site e foto pelo WhatsApp."""
import json

import pytest

from assistente import db, site
from assistente.ferramentas import Contexto, executar

ANA = Contexto("ana", "5534999990001")
OUTRA = Contexto("outra", "5534888880000")


def ex(_f, ctx=ANA, **args):
    return executar(_f, args, ctx)


@pytest.fixture
def dona(monkeypatch, banco):
    monkeypatch.setenv("SITE_TELEFONE", "5534999990001")
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    return banco


def publicado(banco):
    conteudo, tipo = banco.arquivos["site/cardapio.json"]
    assert tipo == "application/json"
    return json.loads(conteudo)


def test_cardapio_so_campos_publicos():
    produtos = [
        {"nome": "Brigadeiro", "custo_centavos": 45, "preco_centavos": 400, "no_site": True, "categoria": "Brigadeiros",
         "descricao": "Belga", "foto_path": "fotos/a.jpg", "receita": {"x": 1}, "usuario_id": "ana", "id": 1},
        {"nome": "Teste", "custo_centavos": 10, "preco_centavos": 20, "no_site": False},
        {"nome": "Torta", "custo_centavos": None, "preco_centavos": None, "no_site": True},
    ]
    itens = site.cardapio(produtos)["itens"]
    assert [i["nome"] for i in itens] == ["Brigadeiro", "Torta"]
    assert set(itens[0]) == {"nome", "categoria", "descricao", "preco", "foto"}
    assert itens[0]["preco"] == "R$ 4,00" and itens[0]["foto"].endswith("/storage/v1/object/public/site/fotos/a.jpg")
    assert itens[1]["preco"] is None and itens[1]["categoria"] == "Outros"
    assert "45" not in json.dumps(itens) and "custo" not in json.dumps(itens)


def test_mostrar_no_site_publica_e_avisa_sem_foto(dona):
    ex("salvar_produto", nome="Torta de Nutella", preco_reais=185, custo_reais=60, categoria="Tortas",
       descricao="Inteira, serve 15")
    r = ex("mostrar_no_site", produto="torta de nutella")
    assert r["ok"] and "aparece no site" in r["confirmacao"] and "foto" in r["confirmacao"]
    item = publicado(dona)["itens"][0]
    assert item == {"nome": "Torta de Nutella", "categoria": "Tortas", "descricao": "Inteira, serve 15",
                    "preco": "R$ 185,00", "foto": None}
    ex("mostrar_no_site", produto="torta de nutella", mostrar=False)
    assert publicado(dona)["itens"] == []


def test_mudar_preco_atualiza_o_site(dona):
    ex("salvar_produto", nome="Brigadeiro", preco_reais=4)
    ex("mostrar_no_site", produto="brigadeiro")
    ex("salvar_produto", nome="brigadeiro", preco_reais=5)
    assert publicado(dona)["itens"][0]["preco"] == "R$ 5,00"


def test_mostrar_no_site_ambiguo_pergunta(dona):
    ex("salvar_precos", itens=[{"nome": "Torta de Nutella", "preco_reais": 185}, {"nome": "Torta de morango", "preco_reais": 150}])
    r = ex("mostrar_no_site", produto="torta")
    assert "erro" in r and "Torta de morango" in r["erro"]
    assert "nao esta na tabela" in ex("mostrar_no_site", produto="coxinha")["erro"]


def test_so_a_dona_publica(dona):
    ex("salvar_produto", ctx=OUTRA, nome="Bolo", preco_reais=30)
    r = ex("mostrar_no_site", ctx=OUTRA, produto="bolo")
    assert "erro" in r and "site" in r["erro"]
    assert "site/cardapio.json" not in dona.arquivos


def test_publicar_falha_nao_quebra(dona, monkeypatch):
    def quebra(*a, **k):
        raise RuntimeError("storage fora")
    monkeypatch.setattr(db, "subir_arquivo", quebra)
    ex("salvar_produto", nome="Brigadeiro", preco_reais=4)
    r = ex("mostrar_no_site", produto="brigadeiro")
    assert r["ok"] and "Não consegui atualizar o site" in r["confirmacao"]


def test_ver_site_lista_o_que_aparece(dona, monkeypatch):
    monkeypatch.setenv("SITE_URL", "https://exemplo.github.io/cardapio")
    ex("salvar_produto", nome="Brigadeiro", preco_reais=4)
    ex("mostrar_no_site", produto="brigadeiro")
    r = ex("ver_site")
    assert r["somente_leitura"] and "Brigadeiro" in r["confirmacao"] and "sem foto" in r["confirmacao"]
    assert "https://exemplo.github.io/cardapio" in r["confirmacao"]


# ---------- foto ----------

def test_foto_do_produto_usa_pendente(dona):
    ex("salvar_produto", nome="Brigadeiro", preco_reais=4)
    ex("mostrar_no_site", produto="brigadeiro")
    path = site.guardar_foto("ana", b"\xff\xd8jpeg", "image/jpeg")
    assert path.startswith("fotos/") and path.endswith(".jpg") and f"site/{path}" in dona.arquivos
    r = ex("foto_do_produto", produto="brigadeiro")
    assert r["ok"] and "Foto" in r["confirmacao"]
    assert publicado(dona)["itens"][0]["foto"].endswith(path)
    assert db.pegar_foto_pendente("ana") is None


def test_foto_sem_produto_pergunta(dona):
    ex("salvar_produto", nome="Brigadeiro", preco_reais=4)
    assert "erro" in ex("foto_do_produto", produto="brigadeiro")        # nenhuma foto chegou
    site.guardar_foto("ana", b"\xff\xd8jpeg", "image/jpeg")
    assert "nao esta na tabela" in ex("foto_do_produto", produto="coxinha")["erro"]
    assert db.pegar_foto_pendente("ana") is not None                    # continua esperando o doce certo


@pytest.mark.parametrize("conteudo,mime", [(b"x", "image/gif"), (b"", "image/jpeg"), (b"x" * (5 * 1024 * 1024 + 1), "image/png")])
def test_foto_invalida_recusada(dona, conteudo, mime):
    with pytest.raises(ValueError):
        site.guardar_foto("ana", conteudo, mime)


def test_extrai_imagem_com_legenda():
    from assistente.servidor import extrair_mensagens
    payload = {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "1"}, "messages": [
        {"from": "553497665074", "id": "w1", "type": "image", "image": {"id": "m9", "caption": "brigadeiro", "mime_type": "image/jpeg"}}]}}]}]}
    m = extrair_mensagens(payload)[0]
    assert m["tipo"] == "image" and m["midia_id"] == "m9" and m["legenda"] == "brigadeiro"
