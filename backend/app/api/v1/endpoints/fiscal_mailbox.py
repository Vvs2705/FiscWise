import logging
import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, get_db
from app.models.user import User
from app.domain.fiscal_mailbox.repository import FiscalMailboxRepository
from app.domain.fiscal_mailbox.service import FiscalMailboxService
from app.domain.fiscal_mailbox.schemas import (
    FiscalMailboxMessageResponse,
    FiscalMailboxSyncResult,
    FiscalMailboxProviderStatus,
)
from app.core.integration_mode import is_production_like
from app.domain.fiscal_mailbox.integrations.base import ProviderNotConfiguredError
from app.domain.fiscal_mailbox.integrations.factory import (
    CAIXA_POSTAL_NAO_CONFIGURADA,
    build_fiscal_mailbox_provider,
    current_provider_name,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/fiscal-mailbox", tags=["Fiscal Mailbox"])


def _service(db: AsyncSession) -> FiscalMailboxService:
    return FiscalMailboxService(FiscalMailboxRepository(db))


@router.get("/provider-status", response_model=FiscalMailboxProviderStatus)
async def provider_status(current_user: User = Depends(get_current_user)):
    """Diz à UI se a caixa postal é simulada e se o sync está disponível."""
    from app.domain.ecac.serpro_credenciais import ambiente_trial_ativo

    name = current_provider_name()
    # Trial do SERPRO devolve dados de demonstração: também é simulado.
    simulated = name == "mock" or (name == "serpro" and ambiente_trial_ativo())
    blocked = simulated and is_production_like()
    return FiscalMailboxProviderStatus(
        provider=name,
        simulated=simulated,
        sync_available=not blocked,
        message=CAIXA_POSTAL_NAO_CONFIGURADA if blocked else None,
    )


@router.get("/messages", response_model=List[FiscalMailboxMessageResponse])
async def list_messages(
    client_id: Optional[uuid.UUID] = Query(None),
    risk: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    organ: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await _service(db).list_messages(
        current_user.tenant_id,
        client_id=client_id,
        risk=risk,
        status=status_filter,
        organ=organ,
    )


@router.get("/messages/{message_id}", response_model=FiscalMailboxMessageResponse)
async def get_message(
    message_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    message = await _service(db).get_message(message_id, current_user.tenant_id)
    if not message:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mensagem não encontrada.")
    return message


@router.post("/messages/{message_id}/read", response_model=FiscalMailboxMessageResponse)
async def mark_read(
    message_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    message = await _service(db).set_status(message_id, current_user.tenant_id, "read")
    if not message:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mensagem não encontrada.")
    return message


@router.post("/messages/{message_id}/resolve", response_model=FiscalMailboxMessageResponse)
async def mark_resolved(
    message_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    message = await _service(db).set_status(message_id, current_user.tenant_id, "resolved")
    if not message:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mensagem não encontrada.")
    return message


@router.post("/sync", response_model=FiscalMailboxSyncResult)
async def sync_messages(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Pull new fiscal mailbox messages from the configured provider
    (FISCAL_MAILBOX_PROVIDER: mock | serpro) and ingest them idempotently."""
    try:
        provider = await build_fiscal_mailbox_provider(db, current_user.tenant_id)
    except ProviderNotConfiguredError as exc:
        logger.warning("caixa_postal_indisponivel tenant=%s: %s", current_user.tenant_id, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=CAIXA_POSTAL_NAO_CONFIGURADA,
        )
    return await _service(db).sync_messages(current_user.tenant_id, provider)
