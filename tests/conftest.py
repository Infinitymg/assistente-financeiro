"""Banco falso em memoria, com as mesmas regras do Supabase (cada usuaria so ve o que e dela)."""
from datetime import date, datetime, timezone

import pytest

from assistente import db, ferramentas

HOJE = date(2026, 11, 24)  # terca

# variaveis do .env de verdade que mudariam o comportamento dos testes: cada teste comeca sem elas
_ENV_REAL = ["WHATSAPP_PHONE_NUMBER_ID", "ANTHROPIC_API_KEY", "PROVEDOR_IA", "ANTHROPIC_MODEL", "RESPOSTA_RAPIDA",
             "LIMITE_DIA", "LIMITE_GLOBAL_DIA", "LIMITE_MSGS", "LIMITE_JANELA_S", "NUMEROS_AUTORIZADOS",
             "ASSISTENTE_GROQ_MODEL", "GROQ_TODAS_FERRAMENTAS", "MODO_DEV", "SITE_TELEFONE", "SITE_URL"]


@pytest.fixture(autouse=True)
def _sem_env_real(monkeypatch):
    for nome in _ENV_REAL:
        monkeypatch.delenv(nome, raising=False)


class BancoFalso(list):
    """E a lista de lancamentos (os testes antigos usam como lista) + o resto das tabelas."""

    def __init__(self):
        super().__init__()
        self.produtos: dict = {}
        self.arquivos: dict = {}
        self.fotos_pendentes: dict = {}
        self.avisos: list = []
        self.encomendas: list = []
        self.contas: list = []
        self.pagamentos: list = []
        self.lista: list = []
        self.usuarios: dict = {}
        self.criada_em = "2026-01-01T12:00:00+00:00"
        self._seq = 0

    def novo_id(self):
        self._seq += 1
        return self._seq

    def agora(self):  # relogio do banco falso: os testes de aviso trocam pra controlar o tempo
        return getattr(self, "relogio", None) or datetime(2026, 11, 24, 19, 0, tzinfo=timezone.utc)


@pytest.fixture
def banco(monkeypatch):
    b = BancoFalso()
    monkeypatch.setattr(ferramentas, "_hoje", lambda ctx: HOJE)

    def inserir(uid, tipo, v, desc, cat, dia, encomenda_id=None):
        m = {"id": len(b) + 1, "usuario_id": uid, "tipo": tipo, "valor_centavos": v, "descricao": desc,
             "categoria": cat, "data": dia.isoformat(), "apagado": False, "encomenda_id": encomenda_id}
        b.append(m)
        return m

    def listar(uid, ini, fim, limite=2000):
        r = [m for m in b if m["usuario_id"] == uid and not m["apagado"]
             and ini.isoformat() <= m["data"] <= fim.isoformat()]
        return sorted(r, key=lambda m: (m["data"], m["id"]), reverse=True)[:limite]

    def apagar(uid, mid):
        for m in b:
            if m["id"] == mid and m["usuario_id"] == uid and not m["apagado"]:
                m["apagado"] = True
                return m
        return None

    def obter_mov(uid, mid):
        for m in b:
            if m["id"] == mid and m["usuario_id"] == uid and not m["apagado"]:
                return m
        return None

    def atualizar(uid, mid, campos):
        for m in b:
            if m["id"] == mid and m["usuario_id"] == uid and not m["apagado"]:
                m.update(campos)
                return m
        return None

    def salvar_prod(uid, nome, chave, custo, preco, extras=None):
        p = b.produtos.get((uid, chave)) or {"id": b.novo_id(), "usuario_id": uid}
        p.update({"nome": nome, "nome_chave": chave, "custo_centavos": custo, "preco_centavos": preco})
        p.update(extras or {})
        b.produtos[(uid, chave)] = p
        return p

    def atualizar_prod(uid, pid, campos):
        for p in b.produtos.values():
            if p["id"] == pid and p["usuario_id"] == uid:
                p.update(campos)
                return p
        return None

    def usuario(uid):
        return b.usuarios.setdefault(uid, {"id": uid, "nome": None, "meta_mensal_centavos": None})

    def atualizar_usuario(uid, campos):
        u = usuario(uid)
        u.update(campos)
        return u

    def registrar_aviso(uid, chave, texto):
        if any(a["usuario_id"] == uid and a["chave"] == chave for a in b.avisos):
            return False
        b.avisos.append({"id": b.novo_id(), "usuario_id": uid, "chave": chave, "texto": texto,
                         "criado": b.agora().isoformat(), "entregue": False})
        return True

    def avisos_desde(uid, desde, so_pendentes=False):
        return [dict(a) for a in b.avisos if a["usuario_id"] == uid and a["criado"] >= desde.isoformat()
                and (not so_pendentes or not a["entregue"])]

    def marcar_entregues(uid, ids):
        for a in b.avisos:
            if a["usuario_id"] == uid and a["id"] in ids:
                a["entregue"] = True

    def inserir_enc(uid, cliente, desc, total, recebido, entrega, status="aberta"):
        e = {"id": b.novo_id(), "usuario_id": uid, "cliente": cliente, "descricao": desc,
             "valor_total_centavos": total, "recebido_centavos": recebido, "status": status,
             "data_entrega": entrega.isoformat() if entrega else None}
        b.encomendas.append(e)
        return e

    def obter_enc(uid, eid):
        return next((e for e in b.encomendas if e["id"] == eid and e["usuario_id"] == uid), None)

    def atualizar_enc(uid, eid, campos):
        e = obter_enc(uid, eid)
        if e:
            e.update(campos)
        return e

    def salvar_conta(uid, nome, chave, valor, dia, cat):
        c = next((c for c in b.contas if c["usuario_id"] == uid and c["nome_chave"] == chave), None)
        if not c:
            c = {"id": b.novo_id(), "usuario_id": uid, "nome_chave": chave,
                 "created_at": b.criada_em}  # padrao: criada bem antes (os testes antigos contam com isso)
            b.contas.append(c)
        c.update({"nome": nome, "valor_centavos": valor, "dia_vencimento": dia, "categoria": cat, "ativa": True})
        return c

    def desativar(uid, cid):
        for c in b.contas:
            if c["id"] == cid and c["usuario_id"] == uid and c["ativa"]:
                c["ativa"] = False
                return True
        return False

    def inserir_pag(uid, cid, comp, valor, mid):
        p = {"id": b.novo_id(), "usuario_id": uid, "conta_id": cid, "competencia": comp.isoformat(),
             "valor_centavos": valor, "movimento_id": mid}
        b.pagamentos.append(p)
        return p

    def lista_salvar(uid, itens):
        salvos = []
        for it in itens:
            atual = next((x for x in b.lista if x["usuario_id"] == uid and x["chave"] == it["chave"]), None)
            if atual:
                atual.update({"nome": it["nome"], "quantidade": it.get("quantidade") or atual.get("quantidade")})
            else:
                atual = {"id": b.novo_id(), "usuario_id": uid, **it}
                b.lista.append(atual)
            salvos.append(atual)
        return salvos

    def lista_apagar(uid, ids):
        antes = len(b.lista)
        b.lista[:] = [x for x in b.lista if not (x["usuario_id"] == uid and x["id"] in ids)]
        return antes - len(b.lista)

    for nome, f in {
        "lista_salvar": lista_salvar,
        "lista_itens": lambda uid: sorted([x for x in b.lista if x["usuario_id"] == uid], key=lambda x: x["id"]),
        "lista_apagar": lista_apagar,
        "inserir_movimento": inserir, "listar_movimentos": listar, "apagar_movimento": apagar,
        "atualizar_movimento": atualizar, "obter_movimento": obter_mov, "salvar_produto": salvar_prod, "atualizar_produto": atualizar_prod,
        "subir_arquivo": lambda bucket, path, conteudo, tipo: b.arquivos.__setitem__(f"{bucket}/{path}", (conteudo, tipo)),
        "guardar_foto_pendente": lambda uid, path: b.fotos_pendentes.__setitem__(uid, path),
        "pegar_foto_pendente": lambda uid: b.fotos_pendentes.get(uid),
        "limpar_foto_pendente": lambda uid: b.fotos_pendentes.pop(uid, None),
        "registrar_aviso": registrar_aviso, "avisos_desde": avisos_desde, "marcar_avisos_entregues": marcar_entregues,
        "marcar_ultima_mensagem": lambda uid: atualizar_usuario(uid, {"ultima_msg_em": b.agora().isoformat()}),
        "listar_produtos": lambda uid: [p for (u, _), p in b.produtos.items() if u == uid],
        "obter_usuario": usuario, "atualizar_usuario": atualizar_usuario,
        "inserir_encomenda": inserir_enc, "obter_encomenda": obter_enc, "atualizar_encomenda": atualizar_enc,
        "listar_encomendas": lambda uid, status="aberta": sorted(
            [e for e in b.encomendas if e["usuario_id"] == uid and e["status"] == status],
            key=lambda e: (e["data_entrega"] or "9999", e["id"])),
        "salvar_conta": salvar_conta, "desativar_conta": desativar,
        "listar_contas": lambda uid: sorted([c for c in b.contas if c["usuario_id"] == uid and c["ativa"]],
                                            key=lambda c: c["dia_vencimento"]),
        "pagamentos_da_competencia": lambda uid, comp: [p for p in b.pagamentos if p["usuario_id"] == uid
                                                        and p["competencia"] == comp.isoformat()],
        "inserir_pagamento": inserir_pag,
    }.items():
        monkeypatch.setattr(db, nome, f)
    return b
