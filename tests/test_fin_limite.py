from assistente.limite import LimitePorTelefone


def test_avisa_uma_vez_ignora_depois_e_volta_apos_a_janela():
    t = [0.0]
    lim = LimitePorTelefone(maximo=2, janela_s=60, relogio=lambda: t[0])
    assert [lim.checar("a") for _ in range(2)] == ["ok", "ok"]
    assert lim.checar("a") == "avisar"
    assert lim.checar("a") == "ignorar"
    assert lim.checar("b") == "ok"  # outra pessoa nao e afetada
    t[0] = 61
    assert lim.checar("a") == "ok"
