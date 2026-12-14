"""O pedido à OpenAI usa o modelo novo e os parâmetros que ele aceita.

gpt-4o-mini sai do ar na API em 14/01/2027. O gpt-6-luna é modelo de
raciocínio: o limite vai em max_completion_tokens e não há temperature.
"""

import pytest

from app.core.config import settings
from app.services import ai_fiscal


class _Resposta:
    def __init__(self, status_code, corpo):
        self.status_code = status_code
        self._corpo = corpo
        self.text = str(corpo)

    def json(self):
        return self._corpo


@pytest.fixture
def chamada(monkeypatch):
    visto = {}

    async def falso(method, url, **kwargs):
        visto["payload"] = kwargs["json"]
        return visto.get("resposta") or _Resposta(
            200,
            {"choices": [{"message": {"content": " ok "}}], "usage": {"total_tokens": 42}},
        )

    monkeypatch.setattr(ai_fiscal, "request_with_retry", falso)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "teste")
    return visto


@pytest.mark.asyncio
async def test_usa_gpt_6_luna_com_parametros_de_modelo_de_raciocinio(chamada, monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_MODEL", "gpt-6-luna")
    conteudo, tokens = await ai_fiscal._call_openai([{"role": "user", "content": "oi"}], 600)

    payload = chamada["payload"]
    assert payload["model"] == "gpt-6-luna"
    assert payload["max_completion_tokens"] == 600
    assert payload["reasoning_effort"] == "none"
    assert "max_tokens" not in payload
    assert "temperature" not in payload
    assert (conteudo, tokens) == ("ok", 42)


@pytest.mark.asyncio
async def test_modelo_vazio_na_config_cai_no_padrao(chamada, monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_MODEL", "  ")
    await ai_fiscal._call_openai([{"role": "user", "content": "oi"}], 100)
    assert chamada["payload"]["model"] == "gpt-6-luna"


@pytest.mark.asyncio
async def test_resposta_vazia_vira_none(chamada):
    chamada["resposta"] = _Resposta(
        200, {"choices": [{"message": {"content": None}}], "usage": {"total_tokens": 7}}
    )
    conteudo, _ = await ai_fiscal._call_openai([{"role": "user", "content": "oi"}], 100)
    assert conteudo is None
