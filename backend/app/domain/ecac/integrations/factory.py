"""Escolhe o provider do e-CAC por ECAC_PROVIDER (mock | integra_contador).

Fail-closed: em produção/staging o mock é recusado e um provider desconhecido
também, para a API responder 503 em vez de gravar situação fiscal inventada.
Com integra_contador, a configuração vem das credenciais do escritório
(ou do ambiente trial do SERPRO, só fora de produção): serpro_credenciais.py.
"""

import uuid
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.integration_mode import is_production_like, normalize_provider
from app.domain.ecac.integrations.base import EcacIntegrationProvider
from app.domain.ecac.integrations.integra_contador import IntegraContadorProvider
from app.domain.ecac.integrations.mock import MockEcacIntegrationProvider


ECAC_NAO_CONFIGURADO = (
    "Consulta ao e-CAC exige integração SERPRO Integra Contador (não configurada)."
)


class EcacProviderNotConfiguredError(RuntimeError):
    """Provider do e-CAC indisponível neste ambiente (mensagem pronta para a tela)."""

    def __init__(self, mensagem: str = ECAC_NAO_CONFIGURADO):
        super().__init__(mensagem)
        self.mensagem = mensagem


def provider_name() -> str:
    return normalize_provider(settings.ECAC_PROVIDER)


def checar_provider() -> str:
    """Valida o provider sem abrir credenciais (para responder 503 antes de enfileirar)."""
    name = provider_name()
    if name == "mock":
        if is_production_like():
            raise EcacProviderNotConfiguredError(ECAC_NAO_CONFIGURADO)
        return name
    if name == "integra_contador":
        return name
    raise EcacProviderNotConfiguredError(ECAC_NAO_CONFIGURADO)


async def build_ecac_provider(
    db: Optional[AsyncSession] = None, tenant_id: Optional[uuid.UUID] = None
) -> EcacIntegrationProvider:
    name = checar_provider()
    if name == "mock":
        return MockEcacIntegrationProvider()

    from app.domain.ecac import serpro_credenciais

    if tenant_id is None:
        raise EcacProviderNotConfiguredError(ECAC_NAO_CONFIGURADO)
    try:
        config = await serpro_credenciais.carregar_config(db, tenant_id)
    except serpro_credenciais.SerproNaoConfigurado as exc:
        raise EcacProviderNotConfiguredError(exc.mensagem) from exc
    return IntegraContadorProvider(config)
