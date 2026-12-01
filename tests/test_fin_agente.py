from types import SimpleNamespace as NS
import json

import anthropic
import groq
import httpx
import pytest

from assistente import agente
from assistente.agente import Chamada, Resposta
from assistente.ferramentas import SCHEMAS, Contexto
from assistente.prompt import montar_prompt

CTX = Contexto("u1", "5534999990000")
LIXO_VAZADO = "*Preço *\n\n\n\n—\n\n\n...\n\n...\n\n...\n\nWe need to respond with suggested price. Format: *Preço sugerido* R$ 4,00"


def resp(texto="", chamadas=()):
    return Resposta(texto, list(chamadas))


def tool_call(nome="resumo", args="{}", id="t1"):
    return Chamada(id, nome, args)


# ---------- filtro de resposta ----------

@pytest.mark.parametrize("texto", [
    "*Entrada* de R$ 90,00 – 3 bolos de cenoura anotado. ✅",
    "*Entrada* de R$ 15,00 – 5 brigadeiros.\n*Entrada* de R$ 120,00 – 2 tortas.\n*Saída* de R$ 25,00 – embalagem. ✅",
    "*Resumo do mês* (01/11 – 24/11)\n\nEntradas: R$ 445,00\nSaídas: R$ 87,00\n\nSobrou: R$ 358,00",
])
def test_respostas_boas_passam(texto):
    assert agente.resposta_valida(texto)


@pytest.mark.parametrize("texto", [
    "", "   ", LIXO_VAZADO, "We need to respond with a price.", "Anotado...\n\n...\n\n... ok",
    "*Entrada *\n\n\n\n...", "Oi\n\n\n\nOi",
])
def test_lixo_e_barrado(texto):
    assert not agente.resposta_valida(texto)


# ---------- laco principal (IA falsa) ----------

@pytest.fixture
def modelo(monkeypatch):
    def preparar(*respostas):
        fila = list(respostas)
        temps = []
        monkeypatch.setattr(agente, "_chamar",
                            lambda sistema, hist, temperatura=0.2: temps.append(temperatura) or fila.pop(0))
        return temps
    return preparar


def test_resposta_com_lixo_e_refeita_e_o_lixo_nao_entra_no_historico(modelo):
    temps = modelo(resp(LIXO_VAZADO), resp("*Preço sugerido* R$ 4,00 por brigadeiro ✅"))
    hist = []
    r = agente.responder(hist, "por quanto vendo?", CTX)
    assert r == "*Preço sugerido* R$ 4,00 por brigadeiro ✅"
    assert [h["role"] for h in hist] == ["user", "assistant"] and "We need" not in str(hist)
    assert temps[1] > temps[0]


def test_so_lixo_vira_pedido_de_desculpa_nunca_lixo(modelo):
    modelo(resp(LIXO_VAZADO), resp(""), resp(LIXO_VAZADO))
    hist = []
    assert agente.responder(hist, "oi", CTX) == agente.FALLBACK
    assert hist[-1] == {"role": "assistant", "content": agente.FALLBACK}


def test_texto_junto_da_chamada_de_ferramenta_nao_vai_pro_historico(modelo, monkeypatch):
    monkeypatch.setattr(agente, "executar", lambda nome, args, ctx: {"ok": True})
    modelo(resp("rascunho estranho...", [tool_call()]), resp("Anotado ✅"))
    hist = []
    assert agente.responder(hist, "vendi 90", CTX) == "Anotado ✅"
    assert [h["role"] for h in hist] == ["user", "assistant", "tool", "assistant"]
    assert hist[1]["content"] == "" and hist[1]["tool_calls"][0]["id"] == "t1"


def test_erro_na_api_desfaz_o_historico(monkeypatch):
    def quebra(*a, **k):
        raise RuntimeError("fora do ar")
    monkeypatch.setattr(agente, "_chamar", quebra)
    hist = [{"role": "user", "content": "antes"}]
    with pytest.raises(RuntimeError):
        agente.responder(hist, "oi", CTX)
    assert hist == [{"role": "user", "content": "antes"}]


def test_prompt_proibe_resumo_e_conta_nao_pedidos():
    p = montar_prompt(CTX)
    assert "NUNCA some, subtraia" in p and "NÃO repita" in p and "Não mande resumo" in p and "foguete" in p and "ANOTE direto" in p


# ---------- escolha do provedor e custo ----------

def test_provedor_padrao_e_explicito(monkeypatch):
    monkeypatch.delenv("PROVEDOR_IA", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert agente.provedor() == "groq"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert agente.provedor() == "claude"
    monkeypatch.setenv("PROVEDOR_IA", "groq")
    assert agente.provedor() == "groq"
    monkeypatch.setenv("PROVEDOR_IA", "bobagem")
    assert agente.provedor() == "claude"  # valor invalido: volta ao padrao


def test_custo_estimado():
    assert agente.custo_usd("claude-haiku-5-5", 5000, 200) == pytest.approx(0.0006)
    assert agente.custo_usd("claude-sonnet-5-5", 5000, 200) == pytest.approx(0.012)
    assert agente.custo_usd("modelo-desconhecido", 1000, 1000) == 0.0


# ---------- Claude ----------

HIST = [
    {"role": "user", "content": "vendi 90"},
    {"role": "assistant", "content": "", "tool_calls": [
        {"id": "call.1", "type": "function", "function": {"name": "registrar_lancamento", "arguments": '{"tipo": "entrada"}'}},
        {"id": "call.2", "type": "function", "function": {"name": "resumo", "arguments": "isso nao e json"}}]},
    {"role": "tool", "tool_call_id": "call.1", "content": '{"ok": true}'},
    {"role": "tool", "tool_call_id": "call.2", "content": '{"ok": true}'},
    {"role": "assistant", "content": "Anotado ✅"},
    {"role": "user", "content": "e agora?"},
]


def test_historico_vira_formato_da_anthropic():
    m = agente.para_anthropic(HIST)
    assert [x["role"] for x in m] == ["user", "assistant", "user", "assistant", "user"]
    assert m[0]["content"] == [{"type": "text", "text": "vendi 90"}]
    usos = m[1]["content"]
    assert [b["type"] for b in usos] == ["tool_use", "tool_use"]
    assert usos[0] == {"type": "tool_use", "id": "call_1", "name": "registrar_lancamento", "input": {"tipo": "entrada"}}
    assert usos[1]["input"] == {}  # argumentos quebrados nao derrubam
    # os dois resultados de ferramenta vao juntos, numa unica mensagem do usuario, com o mesmo id (saneado)
    assert [b["tool_use_id"] for b in m[2]["content"]] == ["call_1", "call_2"]
    assert m[3]["content"] == [{"type": "text", "text": "Anotado ✅"}]


def test_historico_sem_papeis_repetidos():
    m = agente.para_anthropic([{"role": "user", "content": "a"}, {"role": "user", "content": "b"}])
    assert len(m) == 1 and len(m[0]["content"]) == 2


@pytest.fixture
def claude_falso(monkeypatch):
    monkeypatch.setattr(agente, "_ate", {})
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    monkeypatch.setenv("PROVEDOR_IA", "claude")
    monkeypatch.setenv("GROQ_API_KEY", "x")
    pedidos, retorno = [], {}

    def create(**kw):
        pedidos.append(kw)
        r = retorno["r"]
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(agente, "_claude", lambda: NS(messages=NS(create=create)))
    return pedidos, retorno


def texto(t):
    return NS(type="text", text=t)


def uso(i=100, o=10):
    return NS(input_tokens=i, output_tokens=o)


def test_claude_devolve_texto_e_mede_tokens(claude_falso):
    pedidos, retorno = claude_falso
    retorno["r"] = NS(content=[texto("Anotado ✅")], usage=uso(4900, 180))
    agente._tl.uso = None
    r = agente._chamar("SISTEMA", [{"role": "user", "content": "oi"}], 0.2)
    assert r == Resposta("Anotado ✅", [])
    p = pedidos[0]
    assert p["model"] == "claude-haiku-5-5" and p["system"] == "SISTEMA" and p["tools"] is agente.TOOLS_CLAUDE
    assert [s["name"] for s in p["tools"]] == [s["name"] for s in SCHEMAS]
    assert "cache_control" in p["tools"][-1] and "cache_control" not in SCHEMAS[-1]  # nao suja o schema original
    assert p["messages"] == [{"role": "user", "content": [
        {"type": "text", "text": "oi", "cache_control": {"type": "ephemeral"}}]}]
    u = agente.ultimo_uso()
    assert (u["modelo"], u["entrada"], u["saida"], u["chamadas"]) == ("claude-haiku-5-5", 4900, 180, 1)


def test_claude_pede_ferramenta(claude_falso):
    pedidos, retorno = claude_falso
    retorno["r"] = NS(content=[texto("vou ver"), NS(type="tool_use", id="toolu_9", name="resumo", input={"periodo": "mes"})],
                      usage=uso())
    r = agente._chamar("S", [{"role": "user", "content": "como estou?"}], 0.2)
    assert r.chamadas == [Chamada("toolu_9", "resumo", '{"periodo": "mes"}')]


def test_claude_fora_do_ar_cai_pro_groq_e_nao_insiste(claude_falso, monkeypatch):
    pedidos, retorno = claude_falso
    retorno["r"] = anthropic.APIConnectionError(request=httpx.Request("POST", "http://x"))
    do_groq = []
    monkeypatch.setattr(agente, "_chamar_groq", lambda s, h, t: do_groq.append(1) or Resposta("do groq", []))
    assert agente._chamar("S", [], 0.2).texto == "do groq"
    assert agente._chamar("S", [], 0.2).texto == "do groq"
    assert len(pedidos) == 1 and len(do_groq) == 2  # o Claude fica de molho: so tentou uma vez


def test_sem_credito_no_claude_tambem_cai_pro_groq(claude_falso, monkeypatch):
    pedidos, retorno = claude_falso
    retorno["r"] = anthropic.BadRequestError(
        "Your credit balance is too low", response=httpx.Response(400, request=httpx.Request("POST", "http://x")), body=None)
    monkeypatch.setattr(agente, "_chamar_groq", lambda s, h, t: Resposta("do groq", []))
    assert agente._chamar("S", [], 0.2).texto == "do groq"


def test_sem_chave_do_groq_o_erro_do_claude_aparece(claude_falso, monkeypatch):
    pedidos, retorno = claude_falso
    monkeypatch.delenv("GROQ_API_KEY")
    retorno["r"] = anthropic.APIConnectionError(request=httpx.Request("POST", "http://x"))
    with pytest.raises(anthropic.APIConnectionError):
        agente._chamar("S", [], 0.2)


def test_provedor_groq_nao_toca_no_claude(claude_falso, monkeypatch):
    pedidos, retorno = claude_falso
    monkeypatch.setenv("PROVEDOR_IA", "groq")
    monkeypatch.setattr(agente, "_chamar_groq", lambda s, h, t: Resposta("do groq", []))
    assert agente._chamar("S", [], 0.2).texto == "do groq" and pedidos == []


# ---------- Groq (reserva) ----------

def _erro(status, texto):
    r = httpx.Response(status, request=httpx.Request("POST", "http://x"))
    cls = groq.RateLimitError if status == 429 else groq.NotFoundError
    return cls(texto, response=r, body=None)


@pytest.fixture
def groq_falso(monkeypatch):
    monkeypatch.setattr(agente, "_ate", {})
    monkeypatch.setattr(agente, "MODELOS", ["m1", "m2", "m3"])
    usados, config = [], {}

    def create(model, **kw):
        usados.append(model)
        r = config.get(model, "ok")
        if isinstance(r, Exception):
            raise r
        return NS(choices=[NS(message=NS(content="ok " + model, tool_calls=None))],
                  usage=NS(prompt_tokens=10, completion_tokens=2))

    monkeypatch.setattr(agente, "_groq", lambda: NS(chat=NS(completions=NS(create=create))))
    return usados, config


TPD = "Rate limit reached for model `m1` on tokens per day (TPD): Limit 200000, Used 197236"


def test_groq_cota_do_dia_acabou_troca_de_modelo_sem_esperar(groq_falso):
    usados, config = groq_falso
    config["m1"] = _erro(429, TPD)
    assert agente._chamar_groq("S", [], 0.2).texto == "ok m2"
    assert usados == ["m1", "m2"] and agente.modelo_atual() == "m2"
    agente._chamar_groq("S", [], 0.2)
    assert usados == ["m1", "m2", "m2"]


def test_groq_modelo_que_saiu_do_ar_e_pulado(groq_falso):
    usados, config = groq_falso
    config["m1"] = _erro(404, "model_not_found")
    assert agente._chamar_groq("S", [], 0.2).texto == "ok m2"


def test_groq_sem_cota_em_nenhum_modelo_levanta_erro_claro(groq_falso):
    usados, config = groq_falso
    for m in ("m1", "m2", "m3"):
        config[m] = _erro(429, TPD)
    with pytest.raises(agente.CotaEsgotada):
        agente._chamar_groq("S", [], 0.2)
    assert agente.modelo_atual() is None


def test_groq_limite_por_minuto_espera_e_tenta_o_mesmo_modelo(groq_falso, monkeypatch):
    usados, config = groq_falso
    esperas = []
    monkeypatch.setattr(agente.time, "sleep", lambda s: esperas.append(s))
    config["m1"] = _erro(429, "Rate limit reached on tokens per minute (TPM)")

    def create(model, **kw):
        usados.append(model)
        if len(usados) == 1:
            raise config["m1"]
        return NS(choices=[NS(message=NS(content="ok", tool_calls=None))], usage=None)
    monkeypatch.setattr(agente, "_groq", lambda: NS(chat=NS(completions=NS(create=create))))
    assert agente._chamar_groq("S", [], 0.2).texto == "ok"
    assert usados == ["m1", "m1"] and esperas == [2]


def test_groq_extras():
    assert agente._extras("openai/gpt-oss-120b")["extra_body"]["include_reasoning"] is False
    assert agente._extras("llama-3.3-70b-versatile") == {}


def test_prompt_traz_hoje_e_ontem_no_formato_da_ferramenta():
    import re as _re
    p = montar_prompt(CTX)
    assert len(_re.findall(r"\d{4}-\d{2}-\d{2}", p)) >= 2 and "corrigir_lancamento" in p


# ---- resposta cortada pelo max_tokens (bug real: ficha tecnica da torta de limao chegava como {} e entrava em loop) ----

def _claude_em_sequencia(monkeypatch, respostas):
    monkeypatch.setattr(agente, "_ate", {})
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    monkeypatch.setenv("PROVEDOR_IA", "claude")
    pedidos, fila = [], list(respostas)

    def create(**kw):
        pedidos.append(kw)
        return fila.pop(0)

    monkeypatch.setattr(agente, "_claude", lambda: NS(messages=NS(create=create)))
    return pedidos


def test_claude_tem_espaco_pra_ficha_tecnica_grande(claude_falso):
    pedidos, retorno = claude_falso
    retorno["r"] = NS(content=[texto("ok")], usage=uso())
    agente._chamar("S", [{"role": "user", "content": "oi"}], 0.2)
    assert pedidos[0]["max_tokens"] >= 4096


def test_resposta_cortada_tenta_de_novo_com_mais_espaco(monkeypatch):
    cheia = {"ingredientes": [{"nome": "Leite condensado", "preco_pacote_reais": 11.78, "tamanho_pacote": 2,
                               "quantidade_usada": 2}], "rendimento": 1}
    pedidos = _claude_em_sequencia(monkeypatch, [
        NS(stop_reason="max_tokens", content=[NS(type="tool_use", id="toolu_1", name="custo_receita", input={})],
           usage=uso()),
        NS(stop_reason="tool_use", content=[NS(type="tool_use", id="toolu_2", name="custo_receita", input=cheia)],
           usage=uso()),
    ])
    r = agente._chamar("S", [{"role": "user", "content": "precifica a torta"}], 0.2)
    assert len(pedidos) == 2 and pedidos[1]["max_tokens"] > pedidos[0]["max_tokens"]
    assert [c.nome for c in r.chamadas] == ["custo_receita"]
    assert json.loads(r.chamadas[0].args) == cheia


def test_resposta_cortada_duas_vezes_nao_executa_ferramenta_pela_metade(monkeypatch):
    cortada = NS(stop_reason="max_tokens", content=[NS(type="tool_use", id="toolu_1", name="custo_receita", input={})],
                 usage=uso())
    _claude_em_sequencia(monkeypatch, [cortada, cortada])
    r = agente._chamar("S", [{"role": "user", "content": "precifica a torta"}], 0.2)
    assert r.chamadas == []
    assert r.texto.strip()  # pede pra mandar em partes, em vez de chamar a ferramenta com {}


def test_ferramenta_que_so_da_erro_para_em_3_voltas_e_nao_suja_o_historico(modelo, monkeypatch):
    chamadas = []
    monkeypatch.setattr(agente, "executar", lambda nome, args, ctx: chamadas.append(nome) or {"erro": "faltou o campo: rendimento"})
    modelo(*[resp("", [tool_call("custo_receita", "{}", id=f"t{i}")]) for i in range(11)])
    hist = [{"role": "user", "content": "oi"}, {"role": "assistant", "content": "oi!"}]
    r = agente.responder(hist, "quanto custa a torta?", CTX)
    assert len(chamadas) == 3 and r == agente.NAO_CONSEGUI
    assert [h["role"] for h in hist] == ["user", "assistant", "user", "assistant"]  # sem tool_calls/tool de erro
    assert hist[-1]["content"] == agente.NAO_CONSEGUI


def test_erro_seguido_de_acerto_continua_normal(modelo, monkeypatch):
    saidas = iter([{"erro": "faltou o campo: x"}, {"ok": True, "confirmacao": "Anotado ✅"}])
    monkeypatch.setattr(agente, "executar", lambda nome, args, ctx: next(saidas))
    modelo(resp("", [tool_call("resumo", "{}", id="a")]), resp("", [tool_call("resumo", "{}", id="b")]),
           resp("Anotei sua venda de R$ 90 ✅"))
    hist = []
    assert agente.responder(hist, "vendi 90", CTX) == "Anotei sua venda de R$ 90 ✅"
    assert [h["role"] for h in hist].count("tool") == 2  # erro isolado seguido de acerto nao e cortado
