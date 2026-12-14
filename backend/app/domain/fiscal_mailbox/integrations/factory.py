"""Builds the fiscal mailbox provider selected by FISCAL_MAILBOX_PROVIDER.

``mock`` (default) keeps the deterministic provider; ``serpro`` wires the
Integra Contador client (credenciais do escritório, ou o trial do SERPRO fora
de produção; ver app/domain/ecac/serpro_credenciais.py) with the tenant's
active accounting clients as contribuintes. In production/staging ``mock`` is refused (503). Fail-closed: an unknown or under-configured provider raises
``ProviderNotConfiguredError`` so the API can answer 503 instead of silently
syncing fake data in production.
"""

import uuid

from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.integration_mode import is_production_like
from app.models.operations import AccountingClient
from app.domain.fiscal_mailbox.integrations.base import (
    FiscalMailboxProvider,
    ProviderNotConfiguredError,
)
from app.domain.fiscal_mailbox.integrations.mock import MockFiscalMailboxProvider
from app.domain.fiscal_mailbox.integrations.serpro import SerproIntegraContadorProvider

CAIXA_POSTAL_NAO_CONFIGURADA = "Caixa postal exige SERPRO (não configurado)"


async def build_fiscal_mailbox_provider(
    db: AsyncSession, tenant_id: uuid.UUID
) -> FiscalMailboxProvider:
    name = (settings.FISCAL_MAILBOX_PROVIDER or "mock").strip().lower()

    if name == "mock":
        if is_production_like():
            # Nunca gravar mensagens simuladas como reais em produção/staging.
            raise ProviderNotConfiguredError(CAIXA_POSTAL_NAO_CONFIGURADA)
        return MockFiscalMailboxProvider()

    if name == "serpro":
        from app.domain.certificados import cofre
        from app.domain.ecac import serpro_credenciais

        try:
            config = await serpro_credenciais.carregar_config(db, tenant_id)
        except serpro_credenciais.SerproNaoConfigurado as exc:
            raise ProviderNotConfiguredError(str(exc)) from exc
        except (cofre.CofreIndisponivel, cofre.CertificadoIndisponivel) as exc:
            raise ProviderNotConfiguredError(str(exc)) from exc

        result = await db.execute(
            select(AccountingClient).where(
                and_(
                    AccountingClient.tenant_id == tenant_id,
                    AccountingClient.status == "active",
                )
            )
        )
        contribuintes = [
            {"cnpj": client.document, "name": client.name}
            for client in result.scalars().all()
            if client.document
        ]
        return SerproIntegraContadorProvider(contribuintes, config)

    raise ProviderNotConfiguredError(CAIXA_POSTAL_NAO_CONFIGURADA)


def current_provider_name() -> str:
    return (settings.FISCAL_MAILBOX_PROVIDER or "mock").strip().lower()
