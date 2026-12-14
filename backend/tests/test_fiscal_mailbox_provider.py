"""Tests for the fiscal mailbox provider factory and the SERPRO provider."""

import json

import httpx
import pytest

from app.core.config import settings
from app.domain.fiscal_mailbox.integrations.base import ProviderNotConfiguredError
from app.domain.fiscal_mailbox.integrations.factory import build_fiscal_mailbox_provider
from app.domain.ecac.integrations.serpro_cliente import SerproConfig
from app.domain.fiscal_mailbox.integrations.mock import MockFiscalMailboxProvider
from app.domain.fiscal_mailbox.integrations.serpro import (
    SerproIntegraContadorProvider,
    _parse_serpro_date,
)

TENANT_ID = "9df4b224-c8dc-4cdf-9bb6-40af6d206e62"


@pytest.mark.asyncio
async def test_factory_defaults_to_mock(monkeypatch):
    monkeypatch.setattr(settings, "FISCAL_MAILBOX_PROVIDER", "mock")
    provider = await build_fiscal_mailbox_provider(None, TENANT_ID)
    assert isinstance(provider, MockFiscalMailboxProvider)


@pytest.mark.asyncio
async def test_factory_serpro_without_credentials_fails_closed(monkeypatch):
    monkeypatch.setattr(settings, "FISCAL_MAILBOX_PROVIDER", "serpro")
    monkeypatch.setattr(settings, "SERPRO_CONSUMER_KEY", "")
    monkeypatch.setattr(settings, "SERPRO_CONSUMER_SECRET", "")
    with pytest.raises(ProviderNotConfiguredError):
        await build_fiscal_mailbox_provider(None, TENANT_ID)


@pytest.mark.asyncio
async def test_factory_unknown_provider_fails_closed(monkeypatch):
    monkeypatch.setattr(settings, "FISCAL_MAILBOX_PROVIDER", "banana")
    with pytest.raises(ProviderNotConfiguredError):
        await build_fiscal_mailbox_provider(None, TENANT_ID)


def _config(base_url="https://gw.test/integra-contador/v1"):
    return SerproConfig(
        ambiente="producao",
        base_url=base_url,
        auth_url="https://auth.test/authenticate",
        contratante_cnpj="11111111000111",
        autor_pedido_cnpj="11111111000111",
        consumer_key="key",
        consumer_secret="secret",
    )


def _serpro_transport(messages_payload, indicador="1", chamadas=None):
    """MockTransport do SERPRO: token, indicador (/Monitorar) e lista (/Consultar)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if chamadas is not None:
            chamadas.append(request.url.path.rsplit("/", 1)[-1])
        if request.url.path.endswith("/authenticate"):
            assert request.headers["Role-Type"] == "TERCEIROS"
            return httpx.Response(
                200,
                json={"access_token": "tok-123", "jwt_token": "jwt-456", "expires_in": 3600},
            )
        assert request.headers["Authorization"] == "Bearer tok-123"
        assert request.headers["jwt_token"] == "jwt-456"
        envelope = json.loads(request.content)
        assert envelope["pedidoDados"]["idSistema"] == "CAIXAPOSTAL"
        if request.url.path.endswith("/Monitorar"):
            assert envelope["pedidoDados"]["idServico"] == "INNOVAMSG63"
            dados = {"codigo": "00", "conteudo": [{"indicadorMensagensNovas": indicador}]}
            return httpx.Response(200, json={"status": 200, "dados": json.dumps(dados)})
        if request.url.path.endswith("/Consultar"):
            assert envelope["pedidoDados"]["idServico"] == "MSGCONTRIBUINTE61"
            assert json.loads(envelope["pedidoDados"]["dados"])["statusLeitura"] == 2
            return httpx.Response(
                200,
                json={"status": 200, "dados": json.dumps(messages_payload)},
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_serpro_provider_maps_messages_to_contract():
    payload = {
        "codigo": "00",
        "conteudo": [{
            "quantidadeMensagens": "2",
            "listaMensagens": [
                {
                    "isn": "0001",
                    "assuntoModelo": "Intimação ++VARIAVEL++",
                    "valorParametroAssunto": "DCTFWeb",
                    "dataEnvio": "20260601",
                    "horaEnvio": "120000",
                    "relevancia": "2",
                    "descricaoOrigem": "Receita Federal",
                    "codigoSistemaRemetente": "DCTFWEB",
                },
                {
                    # Sem id: o mapeador ignora
                    "assuntoModelo": "Mensagem sem id",
                },
            ],
        }],
    }
    async with httpx.AsyncClient(transport=_serpro_transport(payload)) as http_client:
        provider = SerproIntegraContadorProvider(
            [{"cnpj": "12.345.678/0001-90", "name": "Tech Solutions Ltda"}],
            _config(),
            http_client=http_client,
        )
        messages = await provider.fetch_messages(TENANT_ID)

    assert len(messages) == 1
    msg = messages[0]
    assert msg["external_id"] == "serpro-12345678000190-0001"
    assert msg["subject"] == "Intimação DCTFWeb"
    assert msg["client_name"] == "Tech Solutions Ltda"
    assert msg["risk"] == "high"  # relevancia 2 = com relevância
    assert msg["received_at"].startswith("2026-06-01T12:00:00")
    assert "DCTFWEB" in msg["tags"]


@pytest.mark.asyncio
async def test_serpro_sem_mensagens_novas_nao_lista():
    """CXP-01: indicador 0 → só a chamada do indicador, nenhuma listagem (cobrada)."""
    chamadas: list = []
    transport = _serpro_transport({"mensagens": [{"isn": "1"}]}, indicador="0", chamadas=chamadas)
    async with httpx.AsyncClient(transport=transport) as http_client:
        provider = SerproIntegraContadorProvider(
            [{"cnpj": "12345678000190", "name": "Tech"}], _config(), http_client=http_client
        )
        assert await provider.fetch_messages(TENANT_ID) == []
    assert chamadas == ["authenticate", "Monitorar"]


@pytest.mark.asyncio
async def test_serpro_provider_partial_failure_does_not_abort_sync():
    """Um contribuinte com erro (ou sem procuração) é pulado, sem derrubar o lote."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/authenticate"):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        envelope = json.loads(request.content)
        doc = envelope["contribuinte"]["numero"]
        if doc == "11111111000111":
            return httpx.Response(500, json={"erro": "indisponivel"})
        if doc == "33333333000133":
            return httpx.Response(403, json={"mensagens": [{"codigo": "AcessoNegado", "texto": "sem procuração"}]})
        if request.url.path.endswith("/Monitorar"):
            return httpx.Response(200, json={"dados": json.dumps({"conteudo": [{"indicadorMensagensNovas": "2"}]})})
        return httpx.Response(
            200,
            json={"status": 200, "dados": json.dumps({"mensagens": [{"isn": "9", "assunto": "OK"}]})},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        provider = SerproIntegraContadorProvider(
            [
                {"cnpj": "11111111000111", "name": "Falha SA"},
                {"cnpj": "33333333000133", "name": "Sem Procuração ME"},
                {"cnpj": "22222222000122", "name": "Sucesso ME"},
            ],
            _config("https://gw.test/v1"),
            http_client=http_client,
        )
        messages = await provider.fetch_messages(TENANT_ID)

    assert len(messages) == 1
    assert messages[0]["external_id"] == "serpro-22222222000122-9"


def test_parse_serpro_date_formats():
    assert _parse_serpro_date("20260601").startswith("2026-06-01")
    assert _parse_serpro_date("20260601120000").startswith("2026-06-01T12:00:00")
    assert _parse_serpro_date("01/06/2026").startswith("2026-06-01")
    assert _parse_serpro_date("2026-06-01T12:00:00Z").startswith("2026-06-01")
    assert _parse_serpro_date("") is None
    assert _parse_serpro_date("not-a-date") is None
