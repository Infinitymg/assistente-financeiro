import pytest

from assistente.config import autorizados, normalizar_telefone
from assistente.dinheiro import para_centavos, reais


@pytest.mark.parametrize("entrada,esperado", [
    (90, 9000), (12.5, 1250), ("90,50", 9050), ("R$ 1.234,56", 123456), ("0,05", 5), (19.999, 2000)])
def test_para_centavos(entrada, esperado):
    assert para_centavos(entrada) == esperado


@pytest.mark.parametrize("ruim", [0, -5, "abc", None, True, float("nan"), float("inf"), 2_000_000])
def test_valores_invalidos(ruim):
    with pytest.raises(ValueError):
        para_centavos(ruim)


def test_reais_formata_e_aceita_negativo():
    assert reais(9000) == "R$ 90,00"
    assert reais(123456) == "R$ 1.234,56"
    assert reais(-5050) == "-R$ 50,50"
    assert reais(0) == "R$ 0,00"


def test_telefone_ganha_o_nono_digito_e_lista_de_autorizados(monkeypatch):
    assert normalizar_telefone("+55 (34) 9 9999-0000") == "5534999990000"
    assert normalizar_telefone("553499990000") == "5534999990000"  # chegou sem o 9
    monkeypatch.setenv("NUMEROS_AUTORIZADOS", "553499990000, +55 34 98888-7777")
    assert autorizados() == {"5534999990000", "5534988887777"}
    monkeypatch.delenv("NUMEROS_AUTORIZADOS")
    assert autorizados() == set()
