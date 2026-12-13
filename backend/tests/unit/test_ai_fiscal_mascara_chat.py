"""CPF/CNPJ nunca saem sem máscara para a OpenAI, em nenhuma chamada.

A máscara fica em `_call_openai`, a única porta de saída: chat, histórico,
base de conhecimento (RAG), contexto de simulação e recomendações.
"""

import json
import uuid
from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.services import ai_fiscal
from app.services.ai_fiscal import (
    chat_with_fiscal_assistant,
    generate_regime_recommendation,
    mask_brazilian_tax_ids,
)

CPF_PONTUADO = "123.456.789-09"
CPF_CRU = "12345678909"
CNPJ_PONTUADO = "12.345.678/0001-90"
CNPJ_CRU = "12345678000190"
CNPJ_ALFANUMERICO = "12.ABC.345/01DE-35"
TODOS = (CPF_PONTUADO, CPF_CRU, CNPJ_PONTUADO, CNPJ_CRU, CNPJ_ALFANUMERICO)


class _FakeResponse:
    status_code = 200
    text = ""

    def json(self):
        return {
            "choices": [{"message": {"content": "Resposta do assistente."}}],
            "usage": {"total_tokens": 10},
        }


@pytest.fixture
def captura_openai(monkeypatch):
    """Captura o payload enviado à OpenAI sem rede."""
    enviados: list[dict] = []

    async def fake_request(method, url, **kwargs):
        enviados.append(kwargs["json"])
        return _FakeResponse()

    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-teste")
    monkeypatch.setattr(ai_fiscal, "request_with_retry", fake_request)
    return enviados


def test_mascara_formatos_sem_pontuacao_e_alfanumerico() -> None:
    texto = (
        f"CPF {CPF_CRU}, CNPJ {CNPJ_CRU} e CNPJ novo {CNPJ_ALFANUMERICO}; "
        f"também {CPF_PONTUADO} e {CNPJ_PONTUADO}."
    )

    mascarado = mask_brazilian_tax_ids(texto)

    for valor in TODOS:
        assert valor not in mascarado
    assert mascarado.count("[CPF_MASCARADO]") == 2
    assert mascarado.count("[CNPJ_MASCARADO]") == 3


def test_nao_mascara_valores_e_datas() -> None:
    texto = "Faturamento de R$ 1.234.567,89 em 2026-05, DAS de 1500.00 e alíquota de 6%."

    assert mask_brazilian_tax_ids(texto) == texto


@pytest.mark.asyncio
async def test_chat_mascara_mensagem_historico_rag_e_simulacao(monkeypatch, captura_openai) -> None:
    doc = SimpleNamespace(
        title="Procedimento interno",
        source="manual do escritório",
        content=f"Cliente de referência: CNPJ {CNPJ_PONTUADO}.",
    )

    async def fake_rag(**kwargs):
        return [(doc, 90.0)]

    monkeypatch.setattr(ai_fiscal.rag_service, "search_knowledge_base", fake_rag)

    resposta, tokens = await chat_with_fiscal_assistant(
        user_message=f"O CPF {CPF_CRU} pode ser MEI? E o CNPJ {CNPJ_ALFANUMERICO}?",
        conversation_history=[
            {"role": "user", "content": f"Meu cliente tem CPF {CPF_PONTUADO}."},
            {"role": "assistant", "content": f"Anotado o CNPJ {CNPJ_CRU}."},
        ],
        db=None,
        tenant_id=uuid.uuid4(),
        simulation_context={
            "simulation_type": "fator_r",
            "result_data": {"cnpj": CNPJ_PONTUADO, "faturamento": "120000.00"},
        },
    )

    assert resposta == "Resposta do assistente."
    assert tokens == 10
    assert len(captura_openai) == 1
    payload = json.dumps(captura_openai[0], ensure_ascii=False)
    for valor in TODOS:
        assert valor not in payload
    assert "[CPF_MASCARADO]" in payload
    assert "[CNPJ_MASCARADO]" in payload
    # O resto da conversa continua intacto.
    assert "pode ser MEI?" in payload
    assert "manual do escritório" in payload


@pytest.mark.asyncio
async def test_mascara_nao_altera_as_mensagens_originais(monkeypatch, captura_openai) -> None:
    async def fake_rag(**kwargs):
        return []

    monkeypatch.setattr(ai_fiscal.rag_service, "search_knowledge_base", fake_rag)
    historico = [{"role": "user", "content": f"CPF {CPF_PONTUADO}"}]

    await chat_with_fiscal_assistant(
        user_message="Qual regime?",
        conversation_history=historico,
        db=None,
        tenant_id=uuid.uuid4(),
    )

    assert historico == [{"role": "user", "content": f"CPF {CPF_PONTUADO}"}]


@pytest.mark.asyncio
async def test_recomendacao_de_regime_passa_pela_mascara(captura_openai) -> None:
    from decimal import Decimal

    await generate_regime_recommendation(
        annual_revenue=Decimal("120000"),
        annual_costs=Decimal("40000"),
        annual_payroll=Decimal("30000"),
        scenarios=[
            {
                "regime": f"simples (cliente {CNPJ_PONTUADO})",
                "effective_rate": "0.06",
                "total_tax": "7200",
                "is_recommended": True,
            }
        ],
        activity_code="6201-5/01",
    )

    assert len(captura_openai) == 1
    payload = json.dumps(captura_openai[0], ensure_ascii=False)
    assert CNPJ_PONTUADO.upper() not in payload.upper()
    assert "[CNPJ_MASCARADO]".upper() in payload.upper()
    assert "6201-5/01" in payload
    assert "120,000.00" in payload


def test_prompt_explica_a_mascara_para_a_ia():
    """A IA precisa saber que os marcadores são de propósito, para não pedir o número."""
    from app.services.ai_fiscal import _SYSTEM_PROMPT, mask_brazilian_tax_ids

    assert "[CPF_MASCARADO]" in _SYSTEM_PROMPT
    assert "[CNPJ_MASCARADO]" in _SYSTEM_PROMPT
    # O próprio prompt passa pela máscara sem ser alterado.
    assert mask_brazilian_tax_ids(_SYSTEM_PROMPT) == _SYSTEM_PROMPT
