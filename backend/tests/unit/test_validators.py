import pytest
from pydantic import ValidationError
from app.core.validators import validate_cpf, validate_cnpj, validate_cpf_or_cnpj
from app.schemas.operations import AccountingClientCreate


# Documentos gerados aqui, só para teste (Lote K, SEG-06): nenhum CPF ou CNPJ
# real no repositório público. Bases obviamente sintéticas + dígitos calculados.
def _gerar_cpf(base9: str) -> str:
    digitos = [int(d) for d in base9]
    for tamanho in (9, 10):
        soma = sum(d * p for d, p in zip(digitos, range(tamanho + 1, 1, -1)))
        resto = soma % 11
        digitos.append(0 if resto < 2 else 11 - resto)
    return "".join(map(str, digitos))


def _gerar_cnpj(base12: str) -> str:
    digitos = [int(d) for d in base12]
    for pesos in ([5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2], [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]):
        resto = sum(d * p for d, p in zip(digitos, pesos)) % 11
        digitos.append(0 if resto < 2 else 11 - resto)
    return "".join(map(str, digitos))


def _trocar_ultimo(doc: str) -> str:
    return doc[:-1] + str((int(doc[-1]) + 1) % 10)


def _fmt_cpf(c: str) -> str:
    return f"{c[:3]}.{c[3:6]}.{c[6:9]}-{c[9:]}"


def _fmt_cnpj(c: str) -> str:
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}"


CPF_A = _gerar_cpf("123456789")
CPF_B = _gerar_cpf("987654321")
CNPJ_A = _gerar_cnpj("112223330001")  # 11.222.333/0001-81, o exemplo clássico
CNPJ_B = _gerar_cnpj("123456780001")


def test_documentos_gerados_batem_com_o_exemplo_classico():
    assert CPF_A == "12345678909"
    assert CNPJ_A == "11222333000181"


def test_cpf_validation_logic():
    assert validate_cpf("11111111111") is False  # all equal
    assert validate_cpf(CPF_A) is True
    assert validate_cpf(CPF_B) is True
    # Invalid CPFs
    assert validate_cpf("12345678901") is False  # mathematically invalid
    assert validate_cpf(_trocar_ultimo(CPF_A)) is False
    assert validate_cpf(_trocar_ultimo(CPF_B)) is False
    assert validate_cpf("123") is False


def test_cnpj_validation_logic():
    assert validate_cnpj("11111111111111") is False  # all equal
    assert validate_cnpj(CNPJ_A) is True
    assert validate_cnpj(CNPJ_B) is True
    # Invalid CNPJs
    assert validate_cnpj(_trocar_ultimo(CNPJ_A)) is False
    assert validate_cnpj(_trocar_ultimo(CNPJ_B)) is False
    assert validate_cnpj("123") is False


def test_cpf_or_cnpj_utility():
    assert validate_cpf_or_cnpj(CPF_A) is True
    assert validate_cpf_or_cnpj(CNPJ_A) is True
    assert validate_cpf_or_cnpj("12345") is False


def test_accounting_client_validation_success():
    payload = {
        "name": "Acme Inc.",
        "document": _fmt_cnpj(CNPJ_A),
        "entity_type": "pj",
        "email": "contact@acme.com",
        "status": "active",
        "responsible_name": "John Doe",
        "responsible_cpf": _fmt_cpf(CPF_A),
    }
    client = AccountingClientCreate(**payload)
    assert client.name == "Acme Inc."
    assert client.document == _fmt_cnpj(CNPJ_A)
    assert client.responsible_cpf == _fmt_cpf(CPF_A)


def test_accounting_client_validation_invalid_document():
    payload = {
        "name": "Acme Inc.",
        "document": _fmt_cnpj(_trocar_ultimo(CNPJ_A)),
        "entity_type": "pj",
    }
    with pytest.raises(ValidationError) as exc_info:
        AccountingClientCreate(**payload)
    assert "CPF ou CNPJ inválido" in str(exc_info.value)


def test_accounting_client_validation_invalid_responsible_cpf():
    payload = {
        "name": "Acme Inc.",
        "document": _fmt_cnpj(CNPJ_A),
        "entity_type": "pj",
        "responsible_cpf": _fmt_cpf(_trocar_ultimo(CPF_A)),
    }
    with pytest.raises(ValidationError) as exc_info:
        AccountingClientCreate(**payload)
    assert "CPF do responsável inválido" in str(exc_info.value)
