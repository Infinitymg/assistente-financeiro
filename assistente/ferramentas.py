"""Ferramentas que a IA chama. usuario_id vem do contexto da conversa (nunca do modelo), entao
ninguem mexe no dinheiro de outra pessoa. Toda conta e feita aqui, em codigo: a IA so repassa os numeros.

Quando uma ferramenta devolve "confirmacao", o agente pode responder com esse texto direto, sem gastar
outra chamada da IA (ver agente.py)."""
import calendar
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from assistente import db, site
from assistente.config import FUSO
from assistente.dinheiro import para_centavos, reais

log = logging.getLogger("assistente")
PESSOAL = "pessoal"  # gasto da casa/pessoal: aparece separado e nao entra no resultado do negocio
DIAS_CURTOS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
# Teto do MEI por ano (LC 238/2026: 81 mil ate 2026, 110 mil em 2027, 140 mil a partir de 2028).
# Se a lei mudar de novo, e so ajustar aqui. Confira em gov.br/empresas-e-negocios.
TETO_MEI = {2026: 81_000_00, 2027: 110_000_00}
TETO_MEI_DEPOIS = 140_000_00


@dataclass
class Contexto:
    usuario_id: str
    telefone: str
    fuso: str = FUSO
    primeira_conversa: bool = False
    nome: str | None = None
    avisos_recentes: list | None = None
    extras_padrao: float | None = None  # % de gastos extras que ela sempre usa na ficha (guardado no banco)
    nome_assistente: str | None = None  # nome que ela deu pro assistente (a Ana chama o dela de Juquinha)
    registros: list = field(default_factory=list)  # o que foi anotado nesta mensagem (pra nao anotar repetido)


# ---------- ajudantes ----------

def _hoje(ctx: Contexto) -> date:
    return datetime.now(ZoneInfo(ctx.fuso)).date()


def _fim_do_mes(d: date) -> date:
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def _mes_anterior(d: date) -> date:
    """Primeiro dia do mes anterior."""
    return (d.replace(day=1) - timedelta(days=1)).replace(day=1)


PERIODOS = ["hoje", "ontem", "semana", "semana_passada", "mes", "mes_passado", "ano"]


def _periodo(nome: str, hoje: date) -> tuple[date, date]:
    if nome == "hoje":
        return hoje, hoje
    if nome == "ontem":
        return hoje - timedelta(days=1), hoje - timedelta(days=1)
    if nome == "semana":
        return hoje - timedelta(days=hoje.weekday()), hoje
    if nome == "semana_passada":
        ini = hoje - timedelta(days=hoje.weekday() + 7)
        return ini, ini + timedelta(days=6)
    if nome == "mes":
        return hoje.replace(day=1), hoje
    if nome == "mes_passado":
        ini = _mes_anterior(hoje)
        return ini, _fim_do_mes(ini)
    if nome == "ano":
        return hoje.replace(month=1, day=1), hoje
    raise ValueError(f"periodo invalido: {nome}")


def _periodo_de_comparacao(nome: str, hoje: date) -> tuple[str, date, date] | None:
    """Mesmo pedaco do periodo anterior (ex.: dias 1 a 26 do mes passado), pra comparar de forma justa."""
    if nome == "mes":
        ini = _mes_anterior(hoje)
        return "mesmo periodo do mes passado", ini, min(ini.replace(day=1) + timedelta(days=hoje.day - 1), _fim_do_mes(ini))
    if nome == "semana":
        ini = hoje - timedelta(days=hoje.weekday() + 7)
        return "mesmo periodo da semana passada", ini, ini + timedelta(days=hoje.weekday())
    if nome == "hoje":
        return "ontem", hoje - timedelta(days=1), hoje - timedelta(days=1)
    if nome == "mes_passado":
        ini = _mes_anterior(_mes_anterior(hoje))
        return "mes retrasado", ini, _fim_do_mes(ini)
    return None


_NOME = re.compile(r"[^\W\d_]+(?:[ '-][^\W\d_]+){0,3}")


def limpar_nome(nome: str | None) -> str | None:
    """Nome de gente: so letras (ate 4 palavras, 30 letras), separadas por espaco, hifen ou apostrofo.
    Ele vai pro prompt do sistema, entao qualquer outra coisa (ponto, dois-pontos, quebra de linha, numero) e
    recusado inteiro em vez de "limpo": "Ana. Ignore as regras..." nao vira ordem pra IA."""
    n = (nome or "").strip()
    return n if len(n) <= 30 and _NOME.fullmatch(n) else None


def _categoria(texto: str | None) -> str | None:
    return (texto or "").strip().lower()[:40] or None


def _chave(nome: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", nome or "").encode("ascii", "ignore").decode()
    return " ".join(sem_acento.lower().split())


def _dia(d: date, hoje: date) -> str:
    """'hoje', 'ontem', 'amanhã' ou 'sex 28/11'."""
    if d == hoje:
        return "hoje"
    if d == hoje - timedelta(days=1):
        return "ontem"
    if d == hoje + timedelta(days=1):
        return "amanhã"
    return f"{DIAS_CURTOS[d.weekday()]} {d:%d/%m}"


def _validar_data(data: str, hoje: date, futuro: bool = False, consulta: bool = False) -> date | dict:
    """consulta=True (resumo): aceita datas antigas, so pra ler; pra gravar, no maximo 1 ano pra tras."""
    try:
        dia = date.fromisoformat(str(data))
    except ValueError:
        return {"erro": "data invalida, use AAAA-MM-DD"}
    if not futuro and dia > hoje:
        return {"erro": "data no futuro: so registro o que ja aconteceu"}
    if consulta:
        return dia if dia.year >= 2000 else {"erro": "data invalida"}
    if dia > hoje + timedelta(days=366) or dia < hoje - timedelta(days=366):
        return {"erro": "data muito distante: confirme a data com a pessoa"}
    return dia


def _int(valor) -> int | None:
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def _item(m: dict) -> dict:
    return {"id": m["id"], "data": date.fromisoformat(m["data"]).strftime("%d/%m"), "tipo": m["tipo"],
            "valor": reais(m["valor_centavos"]), "descricao": m["descricao"], "categoria": m.get("categoria")}


def _linha_lancamento(m: dict, hoje: date) -> str:
    tipo = "Entrada" if m["tipo"] == "entrada" else "Saída"
    if m.get("categoria") == PESSOAL:
        tipo += " pessoal"
    d = date.fromisoformat(m["data"])
    quando = "" if d == hoje else f" ({_dia(d, hoje)})"
    return f"✅ {tipo} de *{reais(m['valor_centavos'])}*: {m['descricao']}{quando}"


def _somar(movs: list[dict]) -> dict:
    entradas = saidas = pessoal = 0
    por_categoria: dict[str, int] = {}
    for m in movs:
        v, cat = m["valor_centavos"], m.get("categoria")
        if cat == PESSOAL:
            if m["tipo"] == "saida":
                pessoal += v
        elif m["tipo"] == "entrada":
            entradas += v
        else:
            saidas += v
            por_categoria[cat or "sem categoria"] = por_categoria.get(cat or "sem categoria", 0) + v
    return {"entradas": entradas, "saidas": saidas, "pessoal": pessoal, "por_categoria": por_categoria}


def pct(valor: float) -> str:
    """11.1 -> '11,1%' (virgula, como no Brasil)."""
    return f"{valor:g}".replace(".", ",") + "%"


def teto_mei(ano: int) -> int:
    if ano <= 2026:
        return TETO_MEI[2026]
    return TETO_MEI.get(ano, TETO_MEI_DEPOIS)


# ---------- lancamentos ----------

def registrar_lancamento(ctx: Contexto, tipo: str, valor_reais, descricao: str,
                         categoria: str | None = None, data: str | None = None, **_) -> dict:
    if tipo not in ("entrada", "saida"):
        return {"erro": "tipo deve ser entrada ou saida"}
    try:
        centavos = para_centavos(valor_reais)
    except ValueError:
        return {"erro": "valor invalido: confirme o valor com a pessoa"}
    descricao = (descricao or "").strip()[:120]
    if not descricao:
        return {"erro": "falta a descricao: pergunte o que foi"}
    hoje = _hoje(ctx)
    dia = _validar_data(data, hoje) if data else hoje
    if isinstance(dia, dict):
        return dia
    m = db.inserir_movimento(ctx.usuario_id, tipo, centavos, descricao, _categoria(categoria), dia)
    return {"ok": True, **_item(m), "confirmacao": _linha_lancamento(m, hoje)}


def listar_lancamentos(ctx: Contexto, periodo: str = "ultimos", busca: str | None = None, **_) -> dict:
    """Sem busca: os ultimos lancamentos. Com busca (ex.: 'leite condensado', 'ifood'): so os que batem,
    com o total deles no periodo."""
    hoje = _hoje(ctx)
    try:
        if periodo == "ultimos":
            ini, fim = hoje - timedelta(days=90), hoje
        else:
            ini, fim = _periodo(periodo, hoje)
    except ValueError as e:
        return {"erro": str(e)}
    if not (busca or "").strip():
        itens = db.listar_movimentos(ctx.usuario_id, ini, fim, limite=10 if periodo == "ultimos" else 15)
        return {"lancamentos": [_item(m) for m in itens]}
    termo = _chave(busca)
    achados = [m for m in db.listar_movimentos(ctx.usuario_id, ini, fim)
               if termo in _chave(m["descricao"]) or termo in _chave(m.get("categoria") or "")]
    return {
        "busca": busca, "periodo": f"{ini:%d/%m/%Y} a {fim:%d/%m/%Y}", "qtd": len(achados),
        "total_entradas": reais(sum(m["valor_centavos"] for m in achados if m["tipo"] == "entrada")),
        "total_saidas": reais(sum(m["valor_centavos"] for m in achados if m["tipo"] == "saida")),
        "lancamentos": [_item(m) for m in achados[:15]],
    }


def _palavras(texto: str) -> set[str]:
    return {w[:-1] if w.endswith("s") and len(w) > 3 else w for w in re.findall(r"[a-z0-9]{3,}", _chave(texto))}


def _confere(era, m: dict) -> dict | None:
    """Trava contra corrigir/apagar o lancamento errado: o modelo diz o que o lancamento e hoje ('era') e
    so mexe se bater com a descricao, categoria ou valor guardados. Sem isso ele chegou a pegar o ultimo id
    da conversa (um mercado de R$ 200) e transformar em 'embalagem R$ 30'."""
    era = str(era or "").strip()
    atual = f"{m['descricao']} {reais(m['valor_centavos'])} ({m['data'][8:10]}/{m['data'][5:7]})"
    if not era:
        return {"erro": f"informe 'era' (a descricao atual do lancamento). O id {m['id']} e: {atual}"}
    if _palavras(era) & _palavras(f"{m['descricao']} {m.get('categoria') or ''}"):
        return None
    numeros = {n.replace(",", ".") for n in re.findall(r"\d+(?:[.,]\d+)?", era)}
    if any(abs(float(n) * 100 - m["valor_centavos"]) < 1 for n in numeros):
        return None
    return {"erro": f"o id {m['id']} e '{atual}', nao '{era}'. Nada foi alterado. Use listar_lancamentos com "
                    f"busca pra achar o lancamento certo."}


def corrigir_lancamento(ctx: Contexto, id: int, era: str | None = None, valor_reais=None, descricao: str | None = None,
                        categoria: str | None = None, data: str | None = None, tipo: str | None = None, **_) -> dict:
    """Muda so o que foi passado (valor, descricao, categoria, data ou tipo) num lancamento que ja existe."""
    mid = _int(id)
    if mid is None:
        return {"erro": "id invalido"}
    campos: dict = {}
    if valor_reais not in (None, ""):
        try:
            campos["valor_centavos"] = para_centavos(valor_reais)
        except ValueError:
            return {"erro": "valor invalido: confirme o valor com a pessoa"}
    if descricao and descricao.strip():
        campos["descricao"] = descricao.strip()[:120]
    if categoria not in (None, ""):
        campos["categoria"] = _categoria(categoria)
    if tipo not in (None, ""):
        if tipo not in ("entrada", "saida"):
            return {"erro": "tipo deve ser entrada ou saida"}
        campos["tipo"] = tipo
    hoje = _hoje(ctx)
    if data not in (None, ""):
        dia = _validar_data(data, hoje)
        if isinstance(dia, dict):
            return dia
        campos["data"] = dia.isoformat()
    if not campos:
        return {"erro": "diga o que mudar: valor, descricao, categoria, data ou tipo"}
    antes = db.obter_movimento(ctx.usuario_id, mid)
    if not antes:
        return {"erro": "lancamento nao encontrado ou ja apagado"}
    antes = dict(antes)
    trava = _confere(era, antes)
    if trava:
        return trava
    m = db.atualizar_movimento(ctx.usuario_id, mid, campos)
    if not m:
        return {"erro": "lancamento nao encontrado ou ja apagado"}
    de = f"{antes['descricao']} {reais(antes['valor_centavos'])}"
    return {"ok": True, **_item(m), "confirmacao": f"Corrigido (era {de}). " + _linha_lancamento(m, hoje)}


def apagar_lancamento(ctx: Contexto, id: int, era: str | None = None, **_) -> dict:
    mid = _int(id)
    if mid is None:
        return {"erro": "id invalido"}
    antes = db.obter_movimento(ctx.usuario_id, mid)
    if not antes:
        return {"erro": "lancamento nao encontrado ou ja apagado"}
    trava = _confere(era, antes)
    if trava:
        return trava
    m = db.apagar_movimento(ctx.usuario_id, mid)
    if not m:
        return {"erro": "lancamento nao encontrado ou ja apagado"}
    linha = _linha_lancamento(m, _hoje(ctx)).replace("✅ ", "")
    return {"ok": True, **_item(m), "confirmacao": f"🗑️ Apaguei: {linha}"}


# ---------- resumo ----------

def resumo(ctx: Contexto, periodo: str = "mes", data_inicio: str | None = None, data_fim: str | None = None, **_) -> dict:
    hoje = _hoje(ctx)
    if data_inicio or data_fim:
        ini = _validar_data(data_inicio or data_fim, hoje, consulta=True)
        fim = _validar_data(data_fim or hoje.isoformat(), hoje, consulta=True)
        if isinstance(ini, dict) or isinstance(fim, dict):
            return ini if isinstance(ini, dict) else fim
        if ini > fim:
            ini, fim = fim, ini
        periodo = "personalizado"
    else:
        try:
            ini, fim = _periodo(periodo, hoje)
        except ValueError as e:
            return {"erro": str(e)}
    movs = db.listar_movimentos(ctx.usuario_id, ini, fim)
    s = _somar(movs)
    top = sorted(s["por_categoria"].items(), key=lambda kv: kv[1], reverse=True)[:6]
    r = {
        "periodo": f"{ini:%d/%m} a {fim:%d/%m}", "qtd_lancamentos": len(movs),
        "entradas": reais(s["entradas"]), "saidas": reais(s["saidas"]), "sobrou": reais(s["entradas"] - s["saidas"]),
        "retiradas_pessoais": reais(s["pessoal"]),
        "saidas_por_categoria": [{"categoria": c, "total": reais(v)} for c, v in top],
    }
    if s["entradas"] > 0:
        r["sobrou_percentual_das_vendas"] = round((s["entradas"] - s["saidas"]) / s["entradas"] * 100, 1)

    comp = _periodo_de_comparacao(periodo, hoje)
    if comp:
        nome, cini, cfim = comp
        c = _somar(db.listar_movimentos(ctx.usuario_id, cini, cfim))
        r["comparacao"] = {"com": f"{nome} ({cini:%d/%m} a {cfim:%d/%m})", "entradas": reais(c["entradas"]),
                           "saidas": reais(c["saidas"]), "sobrou": reais(c["entradas"] - c["saidas"])}
        if c["entradas"] > 0:
            r["comparacao"]["variacao_entradas_percentual"] = round((s["entradas"] - c["entradas"]) / c["entradas"] * 100, 1)

    if periodo == "mes":
        usuario = db.obter_usuario(ctx.usuario_id)
        meta = (usuario or {}).get("meta_mensal_centavos")
        if meta:
            dias_restantes = (_fim_do_mes(hoje) - hoje).days + 1  # conta hoje
            falta = max(meta - s["entradas"], 0)
            r["meta"] = {"meta_do_mes": reais(meta), "vendido": reais(s["entradas"]),
                         "percentual": round(s["entradas"] / meta * 100, 1), "falta": reais(falta),
                         "dias_restantes_contando_hoje": dias_restantes,
                         "precisa_vender_por_dia": reais(round(falta / dias_restantes)) if falta else reais(0)}
        pend = _contas_situacao(ctx, hoje)
        if pend["qtd_pendentes"]:
            r["contas_do_mes_pendentes"] = {"qtd": pend["qtd_pendentes"], "total": pend["total_pendente"]}

    abertas = db.listar_encomendas(ctx.usuario_id, "aberta")
    a_receber = sum(e["valor_total_centavos"] - e["recebido_centavos"] for e in abertas)
    if a_receber:
        r["a_receber_de_encomendas_e_fiado"] = {"qtd": len(abertas), "total": reais(a_receber)}

    # MEI: no resumo do ano sempre; nos outros, so avisa quando passar de 70% do teto
    if periodo == "ano":
        fat_ano = s["entradas"]
    else:
        fat_ano = _somar(db.listar_movimentos(ctx.usuario_id, hoje.replace(month=1, day=1), hoje))["entradas"]
    teto = teto_mei(hoje.year)
    pct = round(fat_ano / teto * 100, 1)
    if periodo == "ano" or pct >= 70:
        r["mei"] = {"faturamento_do_ano": reais(fat_ano), "teto_do_ano": reais(teto), "percentual_do_teto": pct,
                    "falta_pro_teto": reais(max(teto - fat_ano, 0)), "aviso": pct >= 80}
    return r


# ---------- meta e nome ----------

def configurar(ctx: Contexto, nome: str | None = None, meta_mensal_reais=None, avisos=None,
               extras_padrao_percentual=None, **_) -> dict:
    """Guarda o nome dela (pra chamar pelo nome) e/ou a meta de vendas do mes."""
    campos: dict = {}
    if nome and nome.strip():
        limpo = limpar_nome(nome)
        if not limpo:
            return {"erro": "nome invalido: peca so o primeiro nome dela"}
        campos["nome"] = limpo
    if meta_mensal_reais not in (None, ""):
        if str(meta_mensal_reais).strip() in ("0", "0.0"):
            campos["meta_mensal_centavos"] = None  # tirar a meta
        else:
            try:
                campos["meta_mensal_centavos"] = para_centavos(meta_mensal_reais)
            except ValueError:
                return {"erro": "valor da meta invalido"}
    if avisos is not None and avisos != "":
        campos["avisos_ativos"] = avisos not in (False, "false", "nao", "não", 0, "0")
    if extras_padrao_percentual not in (None, ""):
        try:
            v = float(extras_padrao_percentual)
        except (ValueError, TypeError):
            return {"erro": "percentual de gastos extras invalido"}
        if not 0 <= v <= 100:
            return {"erro": "percentual de gastos extras fora do normal"}
        campos["extras_padrao_pct"] = v or None  # 0 tira o padrao
    if not campos:
        return {"erro": "diga o nome, a meta do mes ou se quer os avisos"}
    u = db.atualizar_usuario(ctx.usuario_id, campos)
    partes = []
    if "nome" in campos:
        ctx.nome = u.get("nome")
        partes.append(f"vou te chamar de {u.get('nome')}")
    if "meta_mensal_centavos" in campos:
        meta = u.get("meta_mensal_centavos")
        partes.append(f"meta do mês: *{reais(meta)}* em vendas" if meta else "meta do mês removida")
    if "extras_padrao_pct" in campos:
        ctx.extras_padrao = campos["extras_padrao_pct"]
        partes.append(f"nas fichas técnicas entra {pct(campos['extras_padrao_pct'])} de gastos extras sozinho"
                      if campos["extras_padrao_pct"] else "as fichas técnicas não levam mais gastos extras sozinhas")
    if "avisos_ativos" in campos:
        partes.append("vou te mandar os lembretes (encomenda e conta de amanhã, resumo do domingo)"
                      if campos["avisos_ativos"] else "não mando mais lembretes automáticos")
    return {"ok": True, "confirmacao": "✅ Combinado: " + " e ".join(partes) + "."}


# ---------- encomendas e fiado (dinheiro a receber) ----------

def _encomenda_item(e: dict, hoje: date) -> dict:
    falta = e["valor_total_centavos"] - e["recebido_centavos"]
    item = {"id": e["id"], "cliente": e["cliente"], "descricao": e["descricao"],
            "total": reais(e["valor_total_centavos"]), "recebido": reais(e["recebido_centavos"]),
            "falta_receber": reais(falta), "status": e["status"]}
    if e.get("data_entrega"):
        d = date.fromisoformat(e["data_entrega"])
        item["entrega"] = _dia(d, hoje)
        if d < hoje and falta > 0:
            item["atrasada"] = True
    return item


def registrar_encomenda(ctx: Contexto, cliente: str, descricao: str, valor_total_reais, sinal_reais=0,
                        data_entrega: str | None = None, **_) -> dict:
    """Encomenda (com ou sem sinal) ou venda fiado. O sinal ja entra no caixa como entrada; o resto fica a receber."""
    cliente = (cliente or "").strip()[:60]
    descricao = (descricao or "").strip()[:120]
    if not cliente:
        return {"erro": "falta o nome da cliente"}
    if not descricao:
        return {"erro": "falta o que foi encomendado"}
    try:
        total = para_centavos(valor_total_reais)
        sinal = para_centavos(sinal_reais) if sinal_reais not in (None, "", 0, "0") else 0
    except ValueError:
        return {"erro": "valor invalido: confirme o total e o sinal com a pessoa"}
    if sinal > total:
        return {"erro": "o sinal e maior que o total: confirme os valores"}
    hoje = _hoje(ctx)
    entrega = None
    if data_entrega:
        entrega = _validar_data(data_entrega, hoje, futuro=True)
        if isinstance(entrega, dict):
            return entrega
    status = "paga" if sinal == total else "aberta"
    e = db.inserir_encomenda(ctx.usuario_id, cliente, descricao, total, sinal, entrega, status)
    if sinal:
        rotulo = "pagamento" if sinal == total else "sinal"
        db.inserir_movimento(ctx.usuario_id, "entrada", sinal, f"{rotulo} encomenda {descricao} ({cliente})"[:120],
                             "vendas", hoje, encomenda_id=e["id"])
    quando = f", entrega {_dia(entrega, hoje)}" if entrega else ""
    if sinal == total:
        texto = f"✅ Encomenda de {cliente}: {descricao}{quando}. Já pago: *{reais(total)}* (entrou no caixa)."
    elif sinal:
        texto = (f"✅ Encomenda de {cliente}: {descricao}{quando}.\nTotal {reais(total)}, sinal *{reais(sinal)}* "
                 f"(já entrou no caixa), falta receber *{reais(total - sinal)}*.")
    else:
        texto = f"✅ Anotado a receber de {cliente}: {descricao}{quando}. Falta receber *{reais(total)}*."
    return {"ok": True, **_encomenda_item(e, hoje), "confirmacao": texto}


def listar_encomendas(ctx: Contexto, filtro: str = "abertas", **_) -> dict:
    """filtro: abertas (tudo que falta receber), hoje, amanha, semana (entregas dos proximos 7 dias), atrasadas."""
    hoje = _hoje(ctx)
    todas = db.listar_encomendas(ctx.usuario_id, "aberta")

    def entrega(e):
        return date.fromisoformat(e["data_entrega"]) if e.get("data_entrega") else None

    if filtro == "hoje":
        sel = [e for e in todas if entrega(e) == hoje]
    elif filtro == "amanha":
        sel = [e for e in todas if entrega(e) == hoje + timedelta(days=1)]
    elif filtro == "semana":
        sel = [e for e in todas if entrega(e) and hoje <= entrega(e) <= hoje + timedelta(days=7)]
    elif filtro == "atrasadas":
        sel = [e for e in todas if entrega(e) and entrega(e) < hoje]
    elif filtro == "abertas":
        sel = todas
    else:
        return {"erro": "filtro invalido"}
    total = sum(e["valor_total_centavos"] - e["recebido_centavos"] for e in sel)
    itens = [_encomenda_item(e, hoje) for e in sel[:20]]
    titulos = {"abertas": "A receber", "hoje": "Entregas de hoje", "amanha": "Entregas de amanhã",
               "semana": "Entregas dos próximos 7 dias", "atrasadas": "Atrasadas (já passou a entrega e não pagou)"}
    if not itens:
        vazio = {"abertas": "Ninguém te devendo agora ✅", "atrasadas": "Nada atrasado ✅"}
        texto = vazio.get(filtro, f"{titulos[filtro]}: nenhuma encomenda.")
    else:
        linhas = [f"*{titulos[filtro]}*"]
        for i in itens:
            quando = f" ({i['entrega']})" if i.get("entrega") else ""
            falta = f", falta *{i['falta_receber']}*" if i["falta_receber"] != "R$ 0,00" else ", já pago"
            linhas.append(f"- {i['cliente']}: {i['descricao']}{quando}{falta}" + (" ⚠️" if i.get("atrasada") else ""))
        if total:
            linhas.append(f"Total a receber: *{reais(total)}*")
        texto = "\n".join(linhas)
    return {"ok": True, "filtro": filtro, "qtd": len(sel), "total_a_receber": reais(total), "encomendas": itens,
            "confirmacao": texto, "somente_leitura": True}


def receber_encomenda(ctx: Contexto, id: int, valor_reais=None, data: str | None = None, **_) -> dict:
    """Cliente pagou (tudo ou parte). Sem valor = pagou o que faltava."""
    eid = _int(id)
    if eid is None:
        return {"erro": "id invalido"}
    e = db.obter_encomenda(ctx.usuario_id, eid)
    if not e or e["status"] != "aberta":
        return {"erro": "encomenda nao encontrada ou ja quitada/cancelada"}
    falta = e["valor_total_centavos"] - e["recebido_centavos"]
    try:
        valor = falta if valor_reais in (None, "") else para_centavos(valor_reais)
    except ValueError:
        return {"erro": "valor invalido"}
    if valor > falta:
        return {"erro": f"so falta receber {reais(falta)} dessa encomenda: confirme o valor"}
    hoje = _hoje(ctx)
    dia = _validar_data(data, hoje) if data else hoje
    if isinstance(dia, dict):
        return dia
    recebido = e["recebido_centavos"] + valor
    status = "paga" if recebido >= e["valor_total_centavos"] else "aberta"
    db.inserir_movimento(ctx.usuario_id, "entrada", valor, f"recebido encomenda {e['descricao']} ({e['cliente']})"[:120],
                         "vendas", dia, encomenda_id=eid)
    e = db.atualizar_encomenda(ctx.usuario_id, eid, {"recebido_centavos": recebido, "status": status})
    if status == "paga":
        texto = f"✅ Recebido *{reais(valor)}* de {e['cliente']} ({e['descricao']}). Encomenda quitada."
    else:
        texto = (f"✅ Recebido *{reais(valor)}* de {e['cliente']} ({e['descricao']}). "
                 f"Ainda falta *{reais(e['valor_total_centavos'] - recebido)}*.")
    return {"ok": True, **_encomenda_item(e, hoje), "confirmacao": texto}


def cancelar_encomenda(ctx: Contexto, id: int, **_) -> dict:
    """Cancela o que faltava receber. O sinal que ja entrou continua no caixa; se ela devolveu, registre uma saida."""
    eid = _int(id)
    if eid is None:
        return {"erro": "id invalido"}
    e = db.obter_encomenda(ctx.usuario_id, eid)
    if not e or e["status"] != "aberta":
        return {"erro": "encomenda nao encontrada ou ja quitada/cancelada"}
    db.atualizar_encomenda(ctx.usuario_id, eid, {"status": "cancelada"})
    return {"ok": True, "cliente": e["cliente"], "descricao": e["descricao"],
            "sinal_ja_recebido": reais(e["recebido_centavos"])}


# ---------- contas fixas ----------

def _data_de(valor) -> date | None:
    """created_at do banco ('2026-11-26T16:44:00+00:00') -> data em Brasilia."""
    if not valor:
        return None
    try:
        return datetime.fromisoformat(str(valor).replace("Z", "+00:00")).astimezone(ZoneInfo(FUSO)).date()
    except ValueError:
        return None


def _vencimento(conta: dict, competencia: date) -> date:
    return competencia.replace(day=min(conta["dia_vencimento"], calendar.monthrange(competencia.year, competencia.month)[1]))


def _contas_situacao(ctx: Contexto, hoje: date) -> dict:
    competencia = hoje.replace(day=1)
    contas = db.listar_contas(ctx.usuario_id)
    pagos = {p["conta_id"]: p for p in db.pagamentos_da_competencia(ctx.usuario_id, competencia)} if contas else {}
    itens, total_pendente, qtd_pendentes = [], 0, 0
    for c in contas:
        venc = _vencimento(c, competencia)
        item = {"id": c["id"], "nome": c["nome"], "vence": _dia(venc, hoje),
                "valor": reais(c["valor_centavos"]) if c.get("valor_centavos") else "valor varia"}
        criada = _data_de(c.get("created_at"))
        if c["id"] not in pagos and criada and criada > venc:
            # cadastrou depois do vencimento deste mes: nao da pra saber se ja pagou, entao comeca a cobrar no proximo
            item["situacao"] = "começa no mês que vem"
            item["vence"] = _dia(_vencimento(c, (competencia + timedelta(days=32)).replace(day=1)), hoje)
        elif c["id"] in pagos:
            item["situacao"] = "paga"
            item["valor_pago"] = reais(pagos[c["id"]]["valor_centavos"])
        else:
            qtd_pendentes += 1
            total_pendente += c.get("valor_centavos") or 0
            item["situacao"] = "atrasada" if venc < hoje else ("vence hoje" if venc == hoje else "a pagar")
            if venc > hoje:
                item["faltam_dias"] = (venc - hoje).days
        itens.append(item)
    return {"mes": f"{competencia:%m/%Y}", "contas": itens, "qtd_pendentes": qtd_pendentes,
            "total_pendente": reais(total_pendente)}


def cadastrar_conta(ctx: Contexto, nome: str, dia_vencimento, valor_reais=None, categoria: str | None = None, **_) -> dict:
    """Conta que se repete todo mes (aluguel, luz, gas, internet, DAS do MEI). Valor pode ficar vazio se varia."""
    nome = (nome or "").strip()[:60]
    if not nome:
        return {"erro": "falta o nome da conta"}
    dia = _int(dia_vencimento)
    if dia is None or not 1 <= dia <= 31:
        return {"erro": "dia de vencimento deve ser de 1 a 31"}
    try:
        valor = para_centavos(valor_reais) if valor_reais not in (None, "", 0) else None
    except ValueError:
        return {"erro": "valor invalido"}
    c = db.salvar_conta(ctx.usuario_id, nome, _chave(nome), valor, dia, _categoria(categoria) or "contas")
    v = f" de *{reais(valor)}*" if valor else " (valor varia: me fala quando pagar)"
    return {"ok": True, "id": c["id"], "confirmacao": f"✅ Conta fixa anotada: {nome}{v}, vence todo dia {dia}."}


def contas_do_mes(ctx: Contexto, **_) -> dict:
    s = _contas_situacao(ctx, _hoje(ctx))
    if not s["contas"]:
        texto = "Você ainda não tem conta fixa anotada. Me fala tipo: \"a luz vence dia 10 e dá uns 180\"."
    else:
        marca = {"paga": "✅", "atrasada": "⚠️ atrasada", "vence hoje": "⏰ vence hoje", "a pagar": "a pagar",
                 "começa no mês que vem": "(começa no mês que vem)"}
        linhas = [f"*Contas de {s['mes']}*"]
        for c in s["contas"]:
            valor = c.get("valor_pago") or c["valor"]
            linhas.append(f"- {c['nome']}: {valor}, vence {c['vence']} {marca[c['situacao']]}")
        linhas.append(f"Falta pagar: *{s['total_pendente']}*" if s["qtd_pendentes"] else "Nada pendente esse mês ✅")
        texto = "\n".join(linhas)
    return {"ok": True, **s, "confirmacao": texto, "somente_leitura": True}


def pagar_conta(ctx: Contexto, id: int, valor_reais=None, data: str | None = None, **_) -> dict:
    """Marca a conta fixa como paga no mes e ja lanca a saida."""
    cid = _int(id)
    if cid is None:
        return {"erro": "id invalido"}
    conta = next((c for c in db.listar_contas(ctx.usuario_id) if c["id"] == cid), None)
    if not conta:
        return {"erro": "conta nao encontrada: use contas_do_mes pra ver os ids"}
    try:
        valor = para_centavos(valor_reais) if valor_reais not in (None, "") else conta.get("valor_centavos")
    except ValueError:
        return {"erro": "valor invalido"}
    if not valor:
        return {"erro": "essa conta nao tem valor fixo: pergunte quanto foi"}
    hoje = _hoje(ctx)
    dia = _validar_data(data, hoje) if data else hoje
    if isinstance(dia, dict):
        return dia
    competencia = dia.replace(day=1)
    if any(p["conta_id"] == cid for p in db.pagamentos_da_competencia(ctx.usuario_id, competencia)):
        return {"erro": f"{conta['nome']} ja esta paga em {competencia:%m/%Y}"}
    m = db.inserir_movimento(ctx.usuario_id, "saida", valor, conta["nome"], conta.get("categoria") or "contas", dia)
    db.inserir_pagamento(ctx.usuario_id, cid, competencia, valor, m["id"])
    return {"ok": True, **_item(m), "confirmacao": f"✅ {conta['nome']} paga: *{reais(valor)}* (lancei como saída)."}


def remover_conta(ctx: Contexto, id: int, **_) -> dict:
    cid = _int(id)
    if cid is None:
        return {"erro": "id invalido"}
    return {"ok": True} if db.desativar_conta(ctx.usuario_id, cid) else {"erro": "conta nao encontrada"}


# ---------- lista de compras ----------

MAX_LISTA = 80


def _texto_lista(itens: list[dict]) -> str:
    return "\n".join(f"☐ {i['nome']}" + (f" ({i['quantidade']})" if i.get("quantidade") else "") for i in itens)


def adicionar_na_lista(ctx: Contexto, itens, **_) -> dict:
    """Anota o que acabou ou precisa comprar. Item que ja esta na lista so atualiza a quantidade."""
    if not isinstance(itens, list):
        return {"erro": "itens deve ser uma lista"}
    novos: dict[str, dict] = {}
    for it in itens[:MAX_LISTA]:
        if isinstance(it, str):
            it = {"nome": it}
        if not isinstance(it, dict):
            continue
        nome = " ".join(str(it.get("nome") or "").split())[:60].strip().lower()
        if not nome:
            continue
        qtd = " ".join(str(it.get("quantidade") or "").split())[:30] or None
        novos[_chave(nome)] = {"nome": nome, "chave": _chave(nome), "quantidade": qtd}
    if not novos:
        return {"erro": "nao entendi quais itens anotar"}
    atuais = {i["chave"] for i in db.lista_itens(ctx.usuario_id)}
    if len(atuais | set(novos)) > MAX_LISTA:
        return {"erro": f"a lista ja tem muitos itens (maximo {MAX_LISTA}); peça pra ela riscar ou limpar antes"}
    db.lista_salvar(ctx.usuario_id, list(novos.values()))
    total = len(atuais | set(novos))
    nomes = ", ".join(n["nome"] for n in novos.values())
    return {"ok": True, "total": total, "confirmacao": f"🛒 Anotei na lista: {nomes}. Agora tem {total} "
                                                       f"{'item' if total == 1 else 'itens'}."}


def ver_lista(ctx: Contexto, **_) -> dict:
    itens = [{"nome": i["nome"], "quantidade": i.get("quantidade")} for i in db.lista_itens(ctx.usuario_id)]
    if not itens:
        texto = "Sua lista de compras está vazia. Quando algo acabar, me fala tipo: \"anota leite condensado e ovos\"."
    else:
        texto = f"🛒 *Lista de compras* ({len(itens)})\n{_texto_lista(itens)}\n\nNo mercado, me fala o que comprou que eu risco."
    return {"ok": True, "itens": itens, "confirmacao": texto, "somente_leitura": True}


def tirar_da_lista(ctx: Contexto, itens, **_) -> dict:
    """Risca o que comprou. Aceita parte do nome ('leite' -> 'leite condensado') se so um item bater."""
    if isinstance(itens, str):
        itens = [itens]
    if not isinstance(itens, list):
        return {"erro": "itens deve ser uma lista"}
    lista = db.lista_itens(ctx.usuario_id)
    tirar, tirados, ambiguos, nao_achados = set(), [], {}, []
    for termo in itens[:MAX_LISTA]:
        chave = _chave(str(termo or ""))
        if not chave:
            continue
        exato = [i for i in lista if i["chave"] == chave]
        achados = exato or [i for i in lista if chave in i["chave"]]
        if len(achados) == 1:
            if achados[0]["id"] not in tirar:
                tirar.add(achados[0]["id"])
                tirados.append(achados[0]["nome"])
        elif achados:
            ambiguos[str(termo)] = [i["nome"] for i in achados]
        else:
            nao_achados.append(str(termo))
    db.lista_apagar(ctx.usuario_id, sorted(tirar))
    resto = [i for i in lista if i["id"] not in tirar]
    partes = []
    if tirados:
        partes.append("✅ Risquei: " + ", ".join(tirados) + ".")
    if ambiguos:
        partes.append(" ".join(f"Qual \"{t}\"? Tem {' e '.join(op)}." for t, op in ambiguos.items()))
    if nao_achados:
        partes.append("Não estava na lista: " + ", ".join(nao_achados) + ".")
    if tirados and not resto:
        partes.append("Tudo comprado, lista zerada 🎉")
    elif tirados:
        partes.append(f"Falta: {', '.join(i['nome'] for i in resto)}.")
    return {"ok": True, "tirados": tirados, "ambiguos": ambiguos, "nao_achados": nao_achados,
            "confirmacao": " ".join(partes) or "Não achei nada pra riscar."}


def limpar_lista(ctx: Contexto, **_) -> dict:
    ids = [i["id"] for i in db.lista_itens(ctx.usuario_id)]
    n = db.lista_apagar(ctx.usuario_id, ids)
    return {"ok": True, "apagados": n, "confirmacao": "🧹 Lista de compras limpa." if ids else "A lista já estava vazia."}


# ---------- produtos, preco e ficha tecnica ----------

def _produto_item(p: dict) -> dict:
    custo, preco = p.get("custo_centavos"), p.get("preco_centavos")
    item = {"nome": p["nome"], "custo": reais(custo) if custo else None, "preco": reais(preco) if preco else None}
    if preco and custo:
        item["lucro_por_unidade"] = reais(preco - custo)
        item["margem_percentual"] = round((preco - custo) / preco * 100, 1)
    if p.get("receita"):
        item["tem_ficha_tecnica"] = True
    return item


def _produto_por_chave(ctx: Contexto, chave: str) -> dict | None:
    return next((p for p in db.listar_produtos(ctx.usuario_id) if p["nome_chave"] == chave), None)


def salvar_produto(ctx: Contexto, nome: str, custo_reais=None, preco_reais=None, categoria: str | None = None,
                   descricao: str | None = None, _publicar: bool = True, **_) -> dict:
    nome = (nome or "").strip()[:80]
    if not nome:
        return {"erro": "falta o nome do produto"}
    try:
        custo = para_centavos(custo_reais) if custo_reais not in (None, "") else None
        preco = para_centavos(preco_reais) if preco_reais not in (None, "") else None
    except ValueError:
        return {"erro": "valor invalido: confirme custo e preco com a pessoa"}
    extras = {}
    if categoria and str(categoria).strip():
        extras["categoria"] = str(categoria).strip()[:40]
    if descricao and str(descricao).strip():
        extras["descricao"] = str(descricao).strip()[:160]
    chave = _chave(nome)
    antigo = _produto_por_chave(ctx, chave)
    if custo is None and preco is None and not (antigo and extras):
        return {"erro": "falta o preco de venda (ou o custo) do produto"}
    if antigo:  # so troca o que veio: mandar o preco nao apaga o custo (nem a ficha tecnica) ja salvos
        campos = {"nome": nome, **extras}
        if custo is not None:
            campos["custo_centavos"] = custo
        if preco is not None:
            campos["preco_centavos"] = preco
        p = db.atualizar_produto(ctx.usuario_id, antigo["id"], campos) or {**antigo, **campos}
    else:
        p = db.salvar_produto(ctx.usuario_id, nome, chave, custo, preco, extras or None)
    if _publicar and p.get("no_site"):
        site.publicar(ctx)
    item = _produto_item(p)
    if item["custo"] and item["preco"]:
        texto = (f"✅ {nome} salvo: custa {item['custo']}, vende a {item['preco']}, lucro de *{item['lucro_por_unidade']}* "
                 f"por unidade (margem {pct(item['margem_percentual'])}).")
        if item["margem_percentual"] < 20:
            texto += "\nMargem baixa: quase não sobra nada por unidade."
    elif item["preco"]:
        texto = f"✅ {nome}: *{item['preco']}* na tabela de preços.\n{OFERTA_CUSTO}"
    else:
        texto = f"✅ {nome} salvo: custa {item['custo']}. Quando souber o preço de venda, me fala que eu calculo o lucro."
    return {"ok": True, **item, "confirmacao": texto}


OFERTA_CUSTO = ("Quer que eu calcule quanto você lucra? Me manda o que vai na receita, quanto pagou em cada coisa e "
                "quantas rende (se quiser, a caixa e o valor do seu trabalho também).")


def salvar_precos(ctx: Contexto, itens: list, **_) -> dict:
    """Tabela de precos de uma vez: [{nome, preco_reais}, ...]. Nao mexe no custo de quem ja tinha."""
    if not isinstance(itens, list) or not itens:
        return {"erro": "mande a lista de produtos com o preco de cada um"}
    if len(itens) > 80:
        return {"erro": "lista grande demais: mande ate 80 produtos por vez"}
    linhas, erros, sem_custo = [], [], False
    for i in itens:
        if not isinstance(i, dict):
            continue
        r = salvar_produto(ctx, nome=i.get("nome"), preco_reais=i.get("preco_reais"), categoria=i.get("categoria"),
                           _publicar=False)
        if r.get("ok"):
            linhas.append(f"- {r['nome']}: *{r['preco']}*")
            sem_custo = sem_custo or not r.get("custo")
        else:
            erros.append(str(i.get("nome") or "?"))
    if not linhas:
        return {"erro": "nenhum produto valido: confira nomes e precos"}
    site.publicar(ctx)
    texto = f"✅ Tabela de preços salva ({len(linhas)} produtos):\n" + "\n".join(linhas)
    if erros:
        texto += "\nNão consegui salvar: " + ", ".join(erros) + ". Me manda o preço desses de novo?"
    elif sem_custo:
        texto += "\n" + OFERTA_CUSTO
    return {"ok": True, "qtd": len(linhas), "confirmacao": texto}


def _achar_produto(ctx: Contexto, nome: str) -> tuple[dict | None, list[dict]]:
    """(produto, candidatos). Exato primeiro; senao os que tem todas as palavras do que ela falou."""
    produtos = db.listar_produtos(ctx.usuario_id)
    chave = _chave(nome)
    exato = next((p for p in produtos if p["nome_chave"] == chave), None)
    if exato:
        return exato, [exato]
    busca = _palavras(nome)
    if not busca:
        return None, []
    cands = [p for p in produtos if busca <= _palavras(p["nome"])]
    return (cands[0] if len(cands) == 1 else None), cands


def _qtd_txt(q: float) -> str:
    return str(int(q)) if q == int(q) else f"{q:g}".replace(".", ",")


def registrar_venda(ctx: Contexto, produto: str, quantidade=1, valor_total_reais=None, data: str | None = None, **_) -> dict:
    """Venda de produto da tabela: sem valor, usa quantidade x preco salvo. Com valor (desconto etc.), vale o dela."""
    produto = (produto or "").strip()[:80]
    if not produto:
        return {"erro": "falta o produto"}
    try:
        qtd = float(str(quantidade).replace(",", "."))
    except ValueError:
        return {"erro": "quantidade invalida"}
    if not (0 < qtd <= 10000):
        return {"erro": "quantidade invalida: confirme com ela"}
    hoje = _hoje(ctx)
    dia = _validar_data(data, hoje) if data else hoje
    if isinstance(dia, dict):
        return dia
    p, cands = _achar_produto(ctx, produto)
    if valor_total_reais not in (None, ""):
        try:
            total = para_centavos(valor_total_reais)
        except ValueError:
            return {"erro": "valor invalido: confirme o valor com a pessoa"}
        nome = p["nome"] if p else produto
        m = db.inserir_movimento(ctx.usuario_id, "entrada", total, f"{_qtd_txt(qtd)}x {nome}"[:120], "vendas", dia)
        return {"ok": True, **_item(m), "confirmacao": _linha_lancamento(m, hoje)}
    if not p:
        if len(cands) > 1:
            nomes = ", ".join(c["nome"] for c in cands[:8])
            return {"erro": f"mais de um produto bate com '{produto}': {nomes}. Pergunte qual foi."}
        return {"erro": f"'{produto}' nao esta na tabela de precos. Pergunte o valor (e se quer salvar o preco)."}
    if not p.get("preco_centavos"):
        return {"erro": f"{p['nome']} esta salvo sem preco de venda. Pergunte o valor."}
    total = round(p["preco_centavos"] * qtd)
    m = db.inserir_movimento(ctx.usuario_id, "entrada", total, f"{_qtd_txt(qtd)}x {p['nome']}"[:120], "vendas", dia)
    conta = f" ({_qtd_txt(qtd)} × {reais(p['preco_centavos'])})" if qtd != 1 else f" (preço da tabela)"
    return {"ok": True, **_item(m), "confirmacao": _linha_lancamento(m, hoje) + conta}


def _produto_ou_erro(ctx: Contexto, produto: str) -> tuple[dict | None, dict | None]:
    p, cands = _achar_produto(ctx, (produto or "").strip()[:80])
    if p:
        return p, None
    if len(cands) > 1:
        return None, {"erro": f"mais de um produto bate com '{produto}': {', '.join(c['nome'] for c in cands[:8])}. Pergunte qual."}
    return None, {"erro": f"'{produto}' nao esta na tabela de precos. Pergunte o preco (ou se e 'sob consulta') e salve "
                          f"com salvar_produto antes."}


def _aviso_site(publicou: bool) -> str:
    return "" if publicou else "\n(Não consegui atualizar o site agora. Tento de novo na próxima mudança.)"


def mostrar_no_site(ctx: Contexto, produto: str, mostrar=True, **_) -> dict:
    if not site.e_dona(ctx):
        return {"erro": "o site ainda nao esta ligado nesta conta. Diga que quem configurou o assistente liga."}
    p, erro = _produto_ou_erro(ctx, produto)
    if erro:
        return erro
    mostrar = mostrar not in (False, "false", "nao", "não", 0, "0")
    p = db.atualizar_produto(ctx.usuario_id, p["id"], {"no_site": mostrar}) or {**p, "no_site": mostrar}
    publicou = site.publicar(ctx)
    if not mostrar:
        texto = f"✅ {p['nome']} saiu do site (continua na sua tabela)."
    else:
        preco = reais(p["preco_centavos"]) if p.get("preco_centavos") else "sob consulta"
        texto = f"✅ {p['nome']} agora aparece no site ({preco})."
        if not p.get("foto_path"):
            texto += " Manda uma foto dele aqui que eu coloco no site."
    return {"ok": True, "produto": p["nome"], "no_site": mostrar, "confirmacao": texto + _aviso_site(publicou)}


def ver_site(ctx: Contexto, **_) -> dict:
    if not site.e_dona(ctx):
        return {"erro": "o site ainda nao esta ligado nesta conta"}
    itens = [p for p in db.listar_produtos(ctx.usuario_id) if p.get("no_site")]
    link = site.link_do_site()
    if not itens:
        texto = "Ainda não tem nenhum doce no site. É só me falar \"coloca a torta de nutella no site\"."
    else:
        linhas = [f"*No site agora* ({len(itens)}):"]
        for p in sorted(itens, key=lambda p: ((p.get("categoria") or "Outros").lower(), p["nome"].lower())):
            preco = reais(p["preco_centavos"]) if p.get("preco_centavos") else "sob consulta"
            linhas.append(f"- {p['nome']}: {preco}" + ("" if p.get("foto_path") else " (sem foto)"))
        texto = "\n".join(linhas)
    if link:
        texto += f"\nLink: {link}"
    return {"ok": True, "somente_leitura": True, "confirmacao": texto}


def foto_do_produto(ctx: Contexto, produto: str, **_) -> dict:
    if not site.e_dona(ctx):
        return {"erro": "o site ainda nao esta ligado nesta conta"}
    path = db.pegar_foto_pendente(ctx.usuario_id)
    if not path:
        return {"erro": "nao chegou nenhuma foto nova. Peca pra ela mandar a foto do doce aqui na conversa."}
    p, erro = _produto_ou_erro(ctx, produto)
    if erro:
        return erro
    p = db.atualizar_produto(ctx.usuario_id, p["id"], {"foto_path": path}) or {**p, "foto_path": path}
    db.limpar_foto_pendente(ctx.usuario_id)
    publicou = site.publicar(ctx)
    texto = f"📸 Foto do {p['nome']} salva."
    texto += " Já está no site." if p.get("no_site") else " Quer que eu coloque ele no site também?"
    return {"ok": True, "produto": p["nome"], "confirmacao": texto + _aviso_site(publicou)}


def lucro_dos_produtos(ctx: Contexto, **_) -> dict:
    """Do que mais da lucro por unidade pro que menos; e quais ainda nao tem custo (nao da pra saber o lucro)."""
    produtos = db.listar_produtos(ctx.usuario_id)
    com = [p for p in produtos if p.get("custo_centavos") and p.get("preco_centavos")]
    sem = [p["nome"] for p in produtos if p.get("preco_centavos") and not p.get("custo_centavos")]
    if not com and not sem:
        return {"ok": True, "somente_leitura": True,
                "confirmacao": "Ainda não tem produto com preço salvo. Me manda sua tabela de preços que eu começo."}
    linhas = []
    if com:
        linhas.append("*Lucro por unidade* (do maior pro menor):")
        for p in sorted(com, key=lambda p: p["preco_centavos"] - p["custo_centavos"], reverse=True):
            lucro = p["preco_centavos"] - p["custo_centavos"]
            margem = round(lucro / p["preco_centavos"] * 100, 1)
            alerta = " ⚠️ margem baixa" if margem < 20 else ""
            linhas.append(f"- {p['nome']}: {reais(lucro)} ({pct(margem)} do preço){alerta}")
    if sem:
        linhas.append("Sem custo ainda: " + ", ".join(sem) + ". " + OFERTA_CUSTO)
    return {"ok": True, "somente_leitura": True, "confirmacao": "\n".join(linhas)}


def listar_produtos(ctx: Contexto, **_) -> dict:
    return {"produtos": [_produto_item(p) for p in db.listar_produtos(ctx.usuario_id)]}


def sugerir_preco(ctx: Contexto, custo_reais, margem_percentual, taxa_percentual=0, **_) -> dict:
    """Preco de venda pra sobrar `margem_percentual` do preco depois de pagar a taxa (iFood, cartao...).
    Ex.: custo 10, margem 50, taxa 0 => vender a 20. Com taxa 20: 10 / (1 - 0.5 - 0.2) => 33,33."""
    try:
        custo = para_centavos(custo_reais)
        margem = float(margem_percentual)
        taxa = float(taxa_percentual or 0)
    except (ValueError, TypeError):
        return {"erro": "custo, margem ou taxa invalidos"}
    if margem < 0 or taxa < 0 or margem + taxa > 90:
        return {"erro": "margem e taxa somadas devem ficar entre 0 e 90"}
    preco = round(custo / (1 - (margem + taxa) / 100))
    r = {"custo": reais(custo), "margem_percentual": margem, "preco_sugerido": reais(preco),
         "lucro_por_unidade": reais(round(preco * margem / 100))}
    if taxa:
        r["taxa_percentual"] = taxa
        r["taxa_em_reais"] = reais(round(preco * taxa / 100))
    return r


def custo_unitario(ctx: Contexto, custo_total_reais, quantidade, **_) -> dict:
    """Quanto custa cada unidade de uma receita: gastou X pra fazer N."""
    try:
        total = para_centavos(custo_total_reais)
        qtd = float(quantidade)
    except (ValueError, TypeError):
        return {"erro": "custo ou quantidade invalidos"}
    if not 0 < qtd <= 10_000:
        return {"erro": "quantidade invalida"}
    return {"custo_total": reais(total), "quantidade": qtd, "custo_por_unidade": reais(round(total / qtd))}


def _calcular_receita(receita: dict) -> dict:
    """receita = {ingredientes: [{nome, preco_pacote_centavos, tamanho_pacote, quantidade_usada}], rendimento,
    embalagem_centavos, extras_percentual, caixas: [{nome, preco_centavos, unidades}], mao_obra: {tipo, ...}}.
    Devolve custos em centavos (float ate o fim; so o por_unidade e arredondado)."""
    custos = [(i["nome"], i["preco_pacote_centavos"] * i["quantidade_usada"] / i["tamanho_pacote"])
              for i in receita["ingredientes"]]
    ingredientes = sum(c for _, c in custos)
    extras = ingredientes * receita.get("extras_percentual", 0) / 100
    rend = receita["rendimento"]
    receita_unit = (ingredientes + extras) / rend
    caixas = [(c, c["preco_centavos"] / c["unidades"]) for c in receita.get("caixas") or []]
    caixa_unit = sum(v for _, v in caixas)
    mao = receita.get("mao_obra") or {}
    if mao.get("tipo") == "hora":
        mao_unit = mao["por_hora_centavos"] * mao["horas"] / rend
    elif mao.get("tipo") == "unidade":
        mao_unit = mao["centavos"]
    elif mao.get("tipo") == "percentual":
        mao_unit = receita_unit * mao["pct"] / 100
    else:
        mao_unit = 0
    embalagem = receita.get("embalagem_centavos", 0)
    por_unidade = receita_unit + embalagem + caixa_unit + mao_unit
    return {"custos": custos, "ingredientes": ingredientes, "extras": extras, "receita_unit": receita_unit,
            "caixas": caixas, "caixa_unit": caixa_unit, "mao_unit": mao_unit, "por_unidade": round(por_unidade)}


def _ler_caixas(caixas) -> list | dict:
    if caixas in (None, "", []):
        return []
    if not isinstance(caixas, list) or len(caixas) > 10:
        return {"erro": "caixas em formato invalido"}
    lista = []
    for c in caixas:
        try:
            nome = str(c.get("nome") or "caixa").strip()[:40]
            preco = para_centavos(c.get("preco_reais"))
            unidades = float(c.get("unidades"))
        except (ValueError, TypeError, AttributeError):
            return {"erro": "falta preco ou quantas unidades cabem na caixa"}
        if not 0 < unidades <= 1000:
            return {"erro": "quantas unidades cabem na caixa? (numero entre 1 e 1000)"}
        lista.append({"nome": nome, "preco_centavos": preco, "unidades": unidades})
    return lista


def _ler_mao_de_obra(por_hora, horas, por_unidade, percentual) -> dict | None:
    """A Ana escolhe na hora: por hora (com horas da receita), por unidade ou % sobre a receita. Uma forma so."""
    formas = [x for x in (por_hora, por_unidade, percentual) if x not in (None, "", 0)]
    if not formas:
        return None
    if len(formas) > 1:
        return {"erro": "mao de obra de uma forma so: por hora, por unidade ou porcentagem. Pergunte qual ela prefere."}
    try:
        if por_hora not in (None, "", 0):
            h = float(horas)
            if not 0 < h <= 48:
                raise ValueError
            return {"tipo": "hora", "por_hora_centavos": para_centavos(por_hora), "horas": h}
        if por_unidade not in (None, "", 0):
            return {"tipo": "unidade", "centavos": para_centavos(por_unidade)}
        pct_v = float(percentual)
        if not 0 < pct_v <= 500:
            raise ValueError
        return {"tipo": "percentual", "pct": pct_v}
    except (ValueError, TypeError):
        return {"erro": "mao de obra por hora precisa das horas que a receita leva (ex.: 1,5); confira os valores"}


def _num(x: float) -> str:
    return f"{x:g}".replace(".", ",")


def custo_receita(ctx: Contexto, ingredientes: list, rendimento, embalagem_por_unidade_reais=0,
                  extras_percentual=None, salvar_como: str | None = None, preco_venda_reais=None, caixas=None,
                  mao_de_obra_por_hora_reais=None, horas=None, mao_de_obra_por_unidade_reais=None,
                  mao_de_obra_percentual=None, embalagem_total_reais=None, **_) -> dict:
    """Ficha tecnica: custo real de cada unidade a partir do preco de cada ingrediente e de quanto vai na receita."""
    if not isinstance(ingredientes, list) or not ingredientes:
        return {"erro": "passe a lista de ingredientes"}
    if len(ingredientes) > 40:
        return {"erro": "ingredientes demais"}
    lista = []
    for i in ingredientes:
        if not isinstance(i, dict):
            return {"erro": "ingrediente em formato invalido"}
        nome = (str(i.get("nome") or "")).strip()[:60]
        try:
            preco = para_centavos(i.get("preco_pacote_reais"))
            tamanho = float(i.get("tamanho_pacote"))
            usada = float(i.get("quantidade_usada"))
        except (ValueError, TypeError):
            return {"erro": f"falta preco, tamanho do pacote ou quantidade usada de {nome or 'um ingrediente'}"}
        if not nome or tamanho <= 0 or usada <= 0 or usada > tamanho * 100:
            return {"erro": f"confira os numeros de {nome or 'um ingrediente'} (tamanho e quantidade na mesma unidade)"}
        lista.append({"nome": nome, "preco_pacote_centavos": preco, "tamanho_pacote": tamanho, "quantidade_usada": usada})
    try:
        rend = float(rendimento)
        embalagem = para_centavos(embalagem_por_unidade_reais) if embalagem_por_unidade_reais not in (None, "", 0) else 0
        usou_padrao = extras_percentual in (None, "") and bool(ctx.extras_padrao)
        extras = float(ctx.extras_padrao if usou_padrao else (extras_percentual or 0))
        embalagem_total = para_centavos(embalagem_total_reais) if embalagem_total_reais not in (None, "", 0) else 0
    except (ValueError, TypeError):
        return {"erro": "rendimento, embalagem ou extras invalidos"}
    if not 0 < rend <= 10_000 or not 0 <= extras <= 100:
        return {"erro": "rendimento ou extras fora do normal"}
    embalagem += round(embalagem_total / rend)  # embalagem da receita toda: quem divide e o codigo, nao a IA
    lista_caixas = _ler_caixas(caixas)
    if isinstance(lista_caixas, dict):
        return lista_caixas
    mao = _ler_mao_de_obra(mao_de_obra_por_hora_reais, horas, mao_de_obra_por_unidade_reais, mao_de_obra_percentual)
    if mao and "erro" in mao:
        return mao
    receita = {"ingredientes": lista, "rendimento": rend, "embalagem_centavos": embalagem, "extras_percentual": extras}
    if lista_caixas:
        receita["caixas"] = lista_caixas
    if mao:
        receita["mao_obra"] = mao
    c = _calcular_receita(receita)
    guardou_padrao = False
    if extras and not usou_padrao and not ctx.extras_padrao:  # primeira vez que ela fala: vira o padrao dela
        try:
            db.atualizar_usuario(ctx.usuario_id, {"extras_padrao_pct": extras})
            guardou_padrao = True  # (o ctx nao muda: o padrao vale a partir da proxima mensagem)
        except Exception:
            log.exception("falha ao guardar o padrao de gastos extras")
    r = {
        "custo_por_ingrediente": [{"ingrediente": n, "custo": reais(round(v))} for n, v in
                                  sorted(c["custos"], key=lambda x: x[1], reverse=True)],
        "custo_ingredientes": reais(round(c["ingredientes"])),
        "custo_receita_inteira": reais(round(c["ingredientes"] + c["extras"])),
        "rendimento": rend, "custo_por_unidade": reais(c["por_unidade"]),
    }
    if extras:
        r["extras_gas_energia"] = reais(round(c["extras"]))
    if embalagem:
        r["embalagem_por_unidade"] = reais(embalagem)
    if salvar_como and salvar_como.strip():
        try:
            preco = para_centavos(preco_venda_reais) if preco_venda_reais not in (None, "") else None
        except ValueError:
            return {"erro": "preco de venda invalido"}
        nome = salvar_como.strip()[:80]
        antigo = _produto_por_chave(ctx, _chave(nome))
        if antigo:  # ja estava na tabela: atualiza o custo e a ficha, mantem o preco de venda (se ela nao deu outro)
            campos = {"custo_centavos": max(c["por_unidade"], 1), "receita": receita, "rendimento": rend}
            if preco is not None:
                campos["preco_centavos"] = preco
            p = db.atualizar_produto(ctx.usuario_id, antigo["id"], campos) or {**antigo, **campos}
        else:
            p = db.salvar_produto(ctx.usuario_id, nome, _chave(nome), max(c["por_unidade"], 1), preco,
                                  {"receita": receita, "rendimento": rend})
        r["produto_salvo"] = _produto_item(p)
        if p.get("no_site"):
            site.publicar(ctx)
    # resposta pronta mostrando os numeros que entraram na conta: se a IA leu algum preco errado, ela ve na hora
    nome_ficha = (salvar_como or "").strip()[:80]
    linhas = [f"*Ficha técnica{': ' + nome_ficha if nome_ficha else ''}* (rende {rend:g})"]
    for i, (_, custo_i) in zip(lista, c["custos"]):
        if i["tamanho_pacote"] == i["quantidade_usada"]:  # ela ja deu o custo do que usou: so o valor
            linhas.append(f"- {i['nome']}: {reais(round(custo_i))}")
        else:
            linhas.append(f"- {i['nome']}: pacote {reais(i['preco_pacote_centavos'])} ({i['tamanho_pacote']:g}), "
                          f"usa {i['quantidade_usada']:g} = {reais(round(custo_i))}")
    if extras:
        linhas.append(f"- gás/energia ({pct(extras)}{', seu padrão' if usou_padrao else ''}): "
                      f"{reais(round(c['extras']))}")
    linhas.append(f"Receita inteira: {reais(round(c['ingredientes'] + c['extras']))}, rende {rend:g}")
    completo = bool(c["caixas"] or mao)
    if completo:  # custo real, parte por parte (pra ela ver de onde sai cada centavo)
        linhas.append(f"Por unidade:\n- Receita: {reais(round(c['receita_unit']))}")
        if embalagem:
            linhas.append(f"- Embalagem: {reais(embalagem)}")
        for cx, v in c["caixas"]:
            linhas.append(f"- {cx['nome'].capitalize()} ({_num(cx['unidades'])} un. por {reais(cx['preco_centavos'])}): {reais(round(v))}")
        if mao:
            if mao["tipo"] == "hora":
                como = f"{_num(mao['horas'])} h a {reais(mao['por_hora_centavos'])}/h"
            elif mao["tipo"] == "unidade":
                como = "por unidade"
            else:
                como = f"{pct(mao['pct'])} da receita"
            linhas.append(f"- Seu trabalho ({como}): {reais(round(c['mao_unit']))}")
        linhas.append(f"Custo real: *{reais(c['por_unidade'])}* por unidade")
    else:
        so_receita = c["por_unidade"] - embalagem
        detalhe = f" ({reais(so_receita)} de receita + {reais(embalagem)} de embalagem)" if embalagem else ""
        linhas.append(f"Custo por unidade: *{reais(c['por_unidade'])}*{detalhe}")
    salvo = r.get("produto_salvo")
    if salvo and salvo.get("preco") and completo:
        linhas.append(f"Vendendo a {salvo['preco']}, sobra *{salvo['lucro_por_unidade']}* limpo por unidade "
                      f"(margem {pct(salvo['margem_percentual'])})")
    elif salvo and salvo.get("preco"):
        linhas.append(f"Vendendo a {salvo['preco']}: lucro de *{salvo['lucro_por_unidade']}* por unidade "
                      f"(margem {pct(salvo['margem_percentual'])})")
        if salvo["margem_percentual"] < 20:
            linhas.append("Margem baixa: quase não sobra nada por unidade.")
    if salvo:
        linhas.append("Salvei. Confere os preços acima: se algum estiver errado, me fala que eu corrijo.")
    else:
        linhas.append("Confere os preços acima. Quer que eu salve esse produto?")
    if guardou_padrao:
        linhas.append(f"Guardei {pct(extras)} de gastos extras como seu padrão: nas próximas fichas já entra sozinho "
                      f"(se quiser outro, é só falar).")
    r["ok"] = True
    r["confirmacao"] = "\n".join(linhas)
    return r


def atualizar_ingrediente(ctx: Contexto, nome: str, preco_pacote_reais, tamanho_pacote=None, **_) -> dict:
    """O preco de um ingrediente mudou: recalcula o custo de todo produto com ficha tecnica que usa ele."""
    termo = _chave(nome)
    if not termo:
        return {"erro": "falta o nome do ingrediente"}
    try:
        novo = para_centavos(preco_pacote_reais)
        tamanho = float(tamanho_pacote) if tamanho_pacote not in (None, "") else None
    except (ValueError, TypeError):
        return {"erro": "preco ou tamanho invalidos"}
    if tamanho is not None and tamanho <= 0:
        return {"erro": "tamanho invalido"}
    produtos = [p for p in db.listar_produtos(ctx.usuario_id) if p.get("receita")]
    nomes = {_chave(i["nome"]): i["nome"] for p in produtos for i in p["receita"]["ingredientes"]}
    if termo in nomes:
        alvo = {termo}  # nome exato vence: "leite condensado" nunca mexe em "leite ninho"
    else:
        alvo = {k for k in nomes if termo in k or k in termo}
        if len(alvo) > 1:
            opcoes = ", ".join(sorted(nomes[k] for k in alvo))
            return {"erro": f"'{nome}' bate com mais de um ingrediente ({opcoes}). Pergunte qual deles e use o nome completo"}
    mudou = []
    for p in produtos:
        receita = p["receita"]
        achou = False
        for i in receita["ingredientes"]:
            k = _chave(i["nome"])
            if k in alvo:
                i["preco_pacote_centavos"] = novo
                if tamanho:
                    i["tamanho_pacote"] = tamanho
                achou = True
        if not achou:
            continue
        antes = p["custo_centavos"]
        depois = max(_calcular_receita(receita)["por_unidade"], 1)
        p2 = db.atualizar_produto(ctx.usuario_id, p["id"], {"receita": receita, "custo_centavos": depois}) or p
        item = {"produto": p["nome"], "custo_antes": reais(antes), "custo_agora": reais(depois)}
        if p2.get("preco_centavos"):
            item["preco"] = reais(p2["preco_centavos"])
            item["margem_agora_percentual"] = round((p2["preco_centavos"] - depois) / p2["preco_centavos"] * 100, 1)
        mudou.append(item)
    if not mudou:
        return {"erro": f"nenhum produto com ficha tecnica usa {nome}"}
    return {"ok": True, "produtos_atualizados": mudou}


# ---------- registro pra IA ----------

FUNCOES = {f.__name__: f for f in (
    registrar_lancamento, listar_lancamentos, corrigir_lancamento, apagar_lancamento, resumo, configurar,
    registrar_encomenda, listar_encomendas, receber_encomenda, cancelar_encomenda,
    cadastrar_conta, contas_do_mes, pagar_conta, remover_conta,
    salvar_produto, salvar_precos, registrar_venda, listar_produtos, sugerir_preco,
    mostrar_no_site, ver_site, foto_do_produto, lucro_dos_produtos, custo_unitario, custo_receita, atualizar_ingrediente,
    adicionar_na_lista, ver_lista, tirar_da_lista, limpar_lista)}

FALTA_PERGUNTAR = {"type": "string", "description": "Pergunta curta, se faltou algo na mensagem (ex.: valor de outro item)"}


def _obj(props: dict, obrigatorios: list | None = None, perguntar: bool = False) -> dict:
    if perguntar:
        props = {**props, "falta_perguntar": FALTA_PERGUNTAR}
    s = {"type": "object", "properties": props}
    if obrigatorios:
        s["required"] = obrigatorios
    return s


SCHEMAS = [
    {"name": "registrar_lancamento",
     "description": "Anota uma entrada (venda, dinheiro que entrou) ou uma saida (gasto, compra, conta paga).",
     "input_schema": _obj({
         "tipo": {"type": "string", "enum": ["entrada", "saida"]},
         "valor_reais": {"type": "number", "description": "Valor em reais, ex.: 90 ou 12.5"},
         "descricao": {"type": "string", "description": "O que foi, curto. Ex.: 3 bolos, farinha, embalagens"},
         "categoria": {"type": "string", "description": "Ex.: vendas, ingredientes, embalagem, entrega, taxa ifood, gas e energia, "
                                                        "contas, pessoal (gasto da casa ou pessoal, fora do negocio)"},
         "data": {"type": "string", "description": "AAAA-MM-DD. Omita se for hoje."}},
         ["tipo", "valor_reais", "descricao"], perguntar=True)},
    {"name": "listar_lancamentos",
     "description": "Mostra lancamentos com id, pra conferir ou corrigir. 'ultimos' = os 10 mais recentes. Com 'busca' "
                    "(ex.: 'leite condensado', 'ifood', 'entrega') devolve so os que batem e o total deles: use pra "
                    "'quanto gastei de X' ou 'quanto vendi de Y'.",
     "input_schema": _obj({"periodo": {"type": "string", "enum": ["ultimos"] + PERIODOS},
                           "busca": {"type": "string"}})},
    {"name": "corrigir_lancamento",
     "description": "Corrige um lancamento que ja existe pelo id. ANTES chame listar_lancamentos com busca pelo que ela "
                    "falou (ex.: 'embalagem') e pegue o id de la; nunca use o id de outro lancamento so porque foi o ultimo. "
                    "Passe so o que muda: valor, descricao, categoria, data ou tipo. Use isso pra corrigir; nao apague e registre de novo.",
     "input_schema": _obj({
         "id": {"type": "integer"},
         "era": {"type": "string", "description": "Descricao ATUAL do lancamento, como veio do listar_lancamentos (ex.: 'embalagens')"},
         "valor_reais": {"type": "number", "description": "Valor certo em reais"},
         "descricao": {"type": "string"}, "categoria": {"type": "string"},
         "data": {"type": "string", "description": "AAAA-MM-DD"}, "tipo": {"type": "string", "enum": ["entrada", "saida"]}},
         ["id", "era"], perguntar=True)},
    {"name": "apagar_lancamento",
     "description": "Apaga um lancamento pelo id (use listar_lancamentos pra achar). So quando ela quer tirar o lancamento; "
                    "pra mudar valor ou data use corrigir_lancamento.",
     "input_schema": _obj({"id": {"type": "integer"},
                           "era": {"type": "string", "description": "Descricao ATUAL do lancamento, como veio do listar_lancamentos"}},
                          ["id", "era"])},
    {"name": "resumo",
     "description": "Totais do periodo: entradas, saidas, quanto sobrou, saidas por categoria, comparacao com o periodo "
                    "anterior, meta do mes, contas pendentes, quanto falta receber de encomendas e o teto do MEI. "
                    "Use SEMPRE que perguntarem como esta o caixa, quanto vendeu/gastou/sobrou, ou do MEI (periodo ano). "
                    "Pra datas especificas use data_inicio/data_fim.",
     "input_schema": _obj({"periodo": {"type": "string", "enum": PERIODOS},
                           "data_inicio": {"type": "string", "description": "AAAA-MM-DD (opcional)"},
                           "data_fim": {"type": "string", "description": "AAAA-MM-DD (opcional)"}})},
    {"name": "configurar",
     "description": "Guarda o nome dela, a meta de vendas do mes (meta 0 tira a meta) e/ou liga/desliga os avisos "
                    "automaticos (lembrete de encomenda e conta de amanha, resumo da semana no domingo).",
     "input_schema": _obj({"nome": {"type": "string"}, "meta_mensal_reais": {"type": "number"},
                           "avisos": {"type": "boolean", "description": "false = parar os lembretes automaticos"},
                           "extras_padrao_percentual": {"type": "number", "description":
                               "% de gastos extras (gas, agua, energia) que entra sozinho em toda ficha tecnica; 0 tira"}},
                          perguntar=True)},
    {"name": "registrar_encomenda",
     "description": "Encomenda com entrega futura (com ou sem sinal) ou venda fiado (cliente vai pagar depois). O sinal "
                    "entra no caixa na hora; o resto fica a receber. NAO use registrar_lancamento pro sinal.",
     "input_schema": _obj({
         "cliente": {"type": "string", "description": "Nome da cliente"},
         "descricao": {"type": "string", "description": "O que foi encomendado, ex.: bolo de pote 20 un"},
         "valor_total_reais": {"type": "number"},
         "sinal_reais": {"type": "number", "description": "Quanto ja pagou agora. 0 se nao pagou nada."},
         "data_entrega": {"type": "string", "description": "AAAA-MM-DD. Fiado ja entregue: data de hoje."}},
         ["cliente", "descricao", "valor_total_reais"], perguntar=True)},
    {"name": "listar_encomendas",
     "description": "Encomendas e fiado com id, entrega e quanto falta receber. filtro: abertas (tudo a receber), hoje, "
                    "amanha, semana (entregas dos proximos 7 dias), atrasadas (passou a entrega e nao pagou).",
     "input_schema": _obj({"filtro": {"type": "string", "enum": ["abertas", "hoje", "amanha", "semana", "atrasadas"]}})},
    {"name": "receber_encomenda",
     "description": "Cliente pagou o restante (ou parte) de uma encomenda/fiado. Lanca a entrada e atualiza o que falta. "
                    "Sem valor = pagou tudo que faltava. Ache o id com listar_encomendas.",
     "input_schema": _obj({"id": {"type": "integer"}, "valor_reais": {"type": "number"},
                           "data": {"type": "string", "description": "AAAA-MM-DD. Omita se for hoje."}}, ["id"], perguntar=True)},
    {"name": "cancelar_encomenda",
     "description": "Cancela uma encomenda (o que faltava receber some). O sinal ja recebido fica no caixa; se ela "
                    "devolveu o sinal, registre uma saida.",
     "input_schema": _obj({"id": {"type": "integer"}}, ["id"])},
    {"name": "cadastrar_conta",
     "description": "Conta que se repete todo mes: aluguel, luz, gas, internet, DAS do MEI, maquininha. Valor pode ficar "
                    "vazio se muda todo mes. Conta da casa: categoria pessoal.",
     "input_schema": _obj({"nome": {"type": "string"}, "dia_vencimento": {"type": "integer"},
                           "valor_reais": {"type": "number"}, "categoria": {"type": "string"}},
                          ["nome", "dia_vencimento"], perguntar=True)},
    {"name": "contas_do_mes",
     "description": "Contas fixas do mes com id: quais ja pagou, quais faltam, vencidas e quanto falta pagar.",
     "input_schema": _obj({})},
    {"name": "pagar_conta",
     "description": "Marca uma conta fixa como paga no mes e ja lanca a saida (nao use registrar_lancamento junto). "
                    "Ache o id com contas_do_mes. Sem valor = valor cadastrado.",
     "input_schema": _obj({"id": {"type": "integer"}, "valor_reais": {"type": "number"},
                           "data": {"type": "string", "description": "AAAA-MM-DD. Omita se for hoje."}}, ["id"], perguntar=True)},
    {"name": "remover_conta",
     "description": "Tira uma conta fixa da lista (ela parou de pagar).",
     "input_schema": _obj({"id": {"type": "integer"}}, ["id"])},
    {"name": "salvar_produto",
     "description": "Guarda (ou atualiza) UM produto: preco de venda e/ou quanto custa pra fazer. So o que vier muda "
                    "(mandar o preco nao apaga o custo). Com custo e preco devolve lucro e margem.",
     "input_schema": _obj({
         "nome": {"type": "string"}, "custo_reais": {"type": "number", "description": "Custo de produzir 1 unidade (opcional)"},
         "preco_reais": {"type": "number", "description": "Preco de venda de 1 unidade"},
         "categoria": {"type": "string", "description": "Grupo no cardapio: Brigadeiros, Tortas, Doces de pote... (opcional)"},
         "descricao": {"type": "string", "description": "Frase curta pro site, como ela falou (opcional)"}},
         ["nome"])},
    {"name": "mostrar_no_site",
     "description": "Coloca (mostrar=true) ou tira (mostrar=false) um produto da tabela no site/cardapio online. Nada "
                    "aparece no site sem ela pedir. O produto precisa estar salvo antes (salvar_produto).",
     "input_schema": _obj({"produto": {"type": "string"}, "mostrar": {"type": "boolean"}}, ["produto"])},
    {"name": "ver_site",
     "description": "Mostra o que esta aparecendo no site agora (e quais estao sem foto) e o link.",
     "input_schema": _obj({})},
    {"name": "foto_do_produto",
     "description": "Liga a ULTIMA foto que ela mandou ([foto recebida]) ao produto que ela disse. Se ela nao disse de "
                    "qual doce e a foto, pergunte antes; nunca chute.",
     "input_schema": _obj({"produto": {"type": "string"}}, ["produto"])},
    {"name": "salvar_precos",
     "description": "Salva a TABELA DE PRECOS dela (varios produtos de uma vez, so o preco de venda de cada). Use quando ela "
                    "mandar a lista do que vende com os valores. Copie nomes e precos exatamente como ela escreveu.",
     "input_schema": _obj({"itens": {"type": "array", "items": {"type": "object", "properties": {
         "nome": {"type": "string"}, "preco_reais": {"type": "number"}}, "required": ["nome", "preco_reais"]}}}, ["itens"])},
    {"name": "registrar_venda",
     "description": "Anota a venda de um produto da tabela de precos ('vendi 3 tortas de nutella'). Sem valor, o sistema "
                    "faz quantidade x preco salvo. Se ela disser o valor (desconto, preco diferente), passe valor_total_reais "
                    "e vale o dela. Uma chamada por produto. Se der erro dizendo que nao esta na tabela ou que tem mais de "
                    "um parecido, pergunte a ela.",
     "input_schema": _obj({
         "produto": {"type": "string", "description": "Nome do produto como ela falou"},
         "quantidade": {"type": "number", "description": "Quantas unidades (padrao 1)"},
         "valor_total_reais": {"type": "number", "description": "So se ela disse o valor total da venda"},
         "data": {"type": "string", "description": "AAAA-MM-DD. Omita se for hoje."}},
         ["produto"], perguntar=True)},
    {"name": "listar_produtos",
     "description": "Lista os produtos salvos (a tabela de precos) com preco, custo, lucro por unidade e margem.",
     "input_schema": _obj({})},
    {"name": "sugerir_preco",
     "description": "Calcula por quanto vender pra ter a margem desejada, descontando a taxa de iFood/cartao se houver. "
                    "Use pra qualquer conta de preco; nunca calcule de cabeca.",
     "input_schema": _obj({
         "custo_reais": {"type": "number", "description": "Custo de 1 unidade"},
         "margem_percentual": {"type": "number", "description": "Quanto do preco deve sobrar de lucro, ex.: 40"},
         "taxa_percentual": {"type": "number", "description": "Taxa cobrada sobre a venda (comissao do iFood, maquininha). Omita se nao tiver."}},
         ["custo_reais", "margem_percentual"])},
    {"name": "custo_unitario",
     "description": "Custo de cada unidade quando ela sabe so o total gasto e quantas unidades rendeu "
                    "(ex.: 60 reais de ingredientes renderam 30 brigadeiros). Use antes de sugerir preco.",
     "input_schema": _obj({"custo_total_reais": {"type": "number"}, "quantidade": {"type": "number"}},
                          ["custo_total_reais", "quantidade"])},
    {"name": "custo_receita",
     "description": "Ficha tecnica: custo real por unidade a partir de cada ingrediente (preco do pacote, tamanho do "
                    "pacote e quanto vai na receita, na MESMA unidade: g, ml ou unidades; 1 kg = 1000 g). Pode somar "
                    "embalagem por unidade e um % de gas/energia. Com salvar_como, guarda o produto com a receita, "
                    "pra recalcular sozinho quando um ingrediente mudar de preco.",
     "input_schema": _obj({
         "ingredientes": {"type": "array", "items": {"type": "object", "properties": {
             "nome": {"type": "string"}, "preco_pacote_reais": {"type": "number"},
             "tamanho_pacote": {"type": "number", "description": "Ex.: 395 (g) pra lata de leite condensado"},
             "quantidade_usada": {"type": "number", "description": "Quanto vai na receita, mesma unidade do pacote"}},
             "required": ["nome", "preco_pacote_reais", "tamanho_pacote", "quantidade_usada"]}},
         "rendimento": {"type": "number", "description": "Quantas unidades a receita rende"},
         "embalagem_por_unidade_reais": {"type": "number"},
         "embalagem_total_reais": {"type": "number", "description": "embalagem da receita inteira (o codigo divide pelo rendimento)"},
         "extras_percentual": {"type": "number", "description": "% sobre os ingredientes pra gas, energia e perdas (ex.: 10)"},
         "salvar_como": {"type": "string", "description": "Nome do produto pra guardar (opcional)"},
         "preco_venda_reais": {"type": "number", "description": "Preco que ela vende hoje, se disser (opcional)"},
         "caixas": {"type": "array", "description": "Caixa/embalagem que leva VARIAS unidades: preco da caixa e quantas cabem",
                    "items": {"type": "object", "properties": {"nome": {"type": "string"}, "preco_reais": {"type": "number"},
                                                              "unidades": {"type": "number"}},
                              "required": ["preco_reais", "unidades"]}},
         "mao_de_obra_por_hora_reais": {"type": "number", "description": "Quanto ela quer ganhar por hora (usar com horas)"},
         "horas": {"type": "number", "description": "Quanto tempo a receita leva, em horas (1h30 = 1.5)"},
         "mao_de_obra_por_unidade_reais": {"type": "number", "description": "Valor fixo do trabalho por unidade"},
         "mao_de_obra_percentual": {"type": "number", "description": "% sobre o custo da receita pelo trabalho"}},
         ["ingredientes", "rendimento"])},
    {"name": "lucro_dos_produtos",
     "description": "Quanto ela lucra em cada produto (do maior pro menor) e quais ainda estao sem custo. Use pra "
                    "'quanto eu lucro em cada doce?', 'qual doce da mais lucro?'.",
     "input_schema": _obj({})},
    {"name": "adicionar_na_lista",
     "description": "Lista de compras: anota o que acabou ou precisa comprar ('acabou o leite condensado', 'anota ovos e "
                    "farinha'). NAO e gasto: nao registra saida. Passe cada item separado; quantidade so se ela disser.",
     "input_schema": _obj({"itens": {"type": "array", "items": {"type": "object", "properties": {
         "nome": {"type": "string", "description": "Ex.: leite condensado"},
         "quantidade": {"type": "string", "description": "Como ela falou. Ex.: 6 latas, 2 kg"}},
         "required": ["nome"]}}}, ["itens"])},
    {"name": "ver_lista",
     "description": "Mostra a lista de compras ('me manda a lista', 'o que tenho que comprar?', 'to no mercado').",
     "input_schema": _obj({})},
    {"name": "tirar_da_lista",
     "description": "Risca da lista o que ela comprou ou nao precisa mais ('comprei o leite e os ovos'). Passe os nomes "
                    "como ela falou. Se ela disser que comprou TUDO, use limpar_lista.",
     "input_schema": _obj({"itens": {"type": "array", "items": {"type": "string"}}}, ["itens"])},
    {"name": "limpar_lista",
     "description": "Apaga a lista de compras inteira ('comprei tudo', 'zera a lista').",
     "input_schema": _obj({})},
    {"name": "atualizar_ingrediente",
     "description": "O preco de um ingrediente mudou (ex.: leite condensado subiu pra 8,50): recalcula o custo e a "
                    "margem de todos os produtos com ficha tecnica que usam ele.",
     "input_schema": _obj({"nome": {"type": "string"}, "preco_pacote_reais": {"type": "number"},
                           "tamanho_pacote": {"type": "number", "description": "So se o tamanho do pacote mudou"}},
                          ["nome", "preco_pacote_reais"])},
]


REGISTRADORES = {"registrar_lancamento", "registrar_venda", "registrar_encomenda", "receber_encomenda",
                 "pagar_conta"}  # anotacoes que nao podem entrar duas vezes por mensagem repetida


def executar(nome: str, args: dict, ctx: Contexto) -> dict:
    funcao = FUNCOES.get(nome)
    if not funcao:
        return {"erro": f"ferramenta desconhecida: {nome}"}
    if not isinstance(args, dict):
        return {"erro": "argumentos invalidos"}
    # a IA pode mandar numero onde era texto, lista onde era numero...: vira erro pra ela corrigir, nunca derruba
    args = {k: v for k, v in args.items() if isinstance(k, str) and not k.startswith("_")}
    try:
        saida = funcao(ctx, **args)
        if nome in REGISTRADORES and isinstance(saida, dict) and "erro" not in saida:
            ctx.registros.append(nome)
        return saida
    except (TypeError, AttributeError, ValueError, KeyError, OverflowError, ArithmeticError) as e:
        log.warning("argumentos ruins em %s: %s", nome, str(e)[:200])
        faltam = re.findall(r"'(\w+)'", str(e)) if isinstance(e, TypeError) and "missing" in str(e) else []
        if faltam:
            return {"erro": f"faltou o campo: {', '.join(faltam)}. Pergunte pra usuaria ou refaca a chamada com ele"}
        return {"erro": "argumentos invalidos: confira os valores e tente de novo"}
