"""Notification endpoints for FiscWise

Provides API access to notification messages and manual trigger for pending
document notifications.
"""

import uuid
import logging
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, get_db
from app.core.tenant_guard import ensure_client_in_tenant
from app.models.notification import NotificationMessage
from app.models.user import User

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/notifications", tags=["Notifications"])
# Lembretes a um cliente específico (cockpit do cliente, Modo Foco).
clients_router = APIRouter(prefix="/clients", tags=["Notifications"])


# ─── Schemas ──────────────────────────────────────────────────────────────────

class NotificationMessageOut(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    client_id: Optional[uuid.UUID]
    channel: str
    recipient: str
    subject: Optional[str]
    status: str
    provider: Optional[str]
    sent_at: Optional[str]
    created_at: str

    class Config:
        from_attributes = True


class TriggerNotificationRequest(BaseModel):
    """Manual trigger: notify pending documents for this tenant."""
    competence_month: Optional[str] = None  # "2026-05" format; defaults to current month


class TriggerNotificationResponse(BaseModel):
    sent: int
    skipped: int
    failed: int
    clients_notified: int
    competence_month: str


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _require_admin_or_owner(user: User) -> None:
    if user.role.value not in ("owner", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Só o responsável ou um administrador do escritório pode ver as notificações.",
        )


# ─── Endpoints ────────────────────────────────────────────────────────────────

@router.get("", response_model=list[NotificationMessageOut])
async def list_notifications(
    channel: Optional[str] = Query(default=None, max_length=20),
    status_filter: Optional[str] = Query(default=None, alias="status", max_length=20),
    client_id: Optional[uuid.UUID] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[NotificationMessageOut]:
    """
    List recent notification messages for this tenant.

    Supports filtering by channel, status, and client_id.
    Owner/admin only.
    """
    _require_admin_or_owner(current_user)

    stmt = (
        select(NotificationMessage)
        .where(NotificationMessage.tenant_id == current_user.tenant_id)
        .order_by(desc(NotificationMessage.created_at))
        .limit(limit)
    )

    if channel:
        stmt = stmt.where(NotificationMessage.channel == channel)
    if status_filter:
        stmt = stmt.where(NotificationMessage.status == status_filter)
    if client_id:
        stmt = stmt.where(NotificationMessage.client_id == client_id)

    result = await db.execute(stmt)
    messages = result.scalars().all()

    return [
        NotificationMessageOut(
            id=m.id,
            tenant_id=m.tenant_id,
            client_id=m.client_id,
            channel=m.channel,
            recipient=m.recipient,
            subject=m.subject,
            status=m.status,
            provider=m.provider,
            sent_at=m.sent_at.isoformat() if m.sent_at else None,
            created_at=m.created_at.isoformat(),
        )
        for m in messages
    ]


@router.post("/trigger-pending-docs", response_model=TriggerNotificationResponse)
async def trigger_pending_document_notifications(
    body: TriggerNotificationRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TriggerNotificationResponse:
    """
    Manually trigger pending document notifications for this tenant.

    Useful for immediate dispatch or testing. The weekly scheduler also
    calls this job automatically every Monday at 09:00.

    Owner/admin only.
    """
    from app.services.notification_engine import notify_pending_documents_for_tenant

    _require_admin_or_owner(current_user)

    # Parse competence_month from "YYYY-MM" string or default to current month
    today = date.today()
    if body.competence_month:
        try:
            year_s, month_s = body.competence_month.split("-")
            comp_month = date(int(year_s), int(month_s), 1)
        except (ValueError, AttributeError):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Informe a competência no formato AAAA-MM.",
            )
    else:
        comp_month = date(today.year, today.month, 1)

    result = await notify_pending_documents_for_tenant(
        db,
        tenant_id=current_user.tenant_id,
        competence_month=comp_month,
    )

    logger.info(
        "Manual notification trigger by user=%s (tenant %s): %s",
        current_user.id, current_user.tenant_id, result,
    )

    return TriggerNotificationResponse(
        sent=result.get("sent", 0),
        skipped=result.get("skipped", 0),
        failed=result.get("failed", 0),
        clients_notified=result.get("clients_notified", 0),
        competence_month=comp_month.strftime("%Y-%m"),
    )


@router.get("/stats")
async def notification_stats(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """
    Quick stats: total sent / failed / pending in the last 30 days.

    Owner/admin only.
    """
    from sqlalchemy import func
    from datetime import datetime, timedelta, timezone

    _require_admin_or_owner(current_user)

    thirty_days_ago = datetime.now(timezone.utc) - timedelta(days=30)

    result = await db.execute(
        select(
            NotificationMessage.status,
            func.count().label("cnt"),
        )
        .where(
            NotificationMessage.tenant_id == current_user.tenant_id,
            NotificationMessage.created_at >= thirty_days_ago,
        )
        .group_by(NotificationMessage.status)
    )

    stats: dict[str, int] = {}
    for row in result.all():
        stats[row.status] = int(row.cnt)

    return {
        "period": "last_30_days",
        "sent": stats.get("sent", 0),
        "skipped": stats.get("skipped", 0),
        "failed": stats.get("failed", 0),
        "pending": stats.get("pending", 0),
        "total": sum(stats.values()),
    }


# ─── Certificate Expiry Warning ───────────────────────────────────────────────

class CertExpiryWarningRequest(BaseModel):
    client_id: uuid.UUID
    client_name: str
    cert_label: str
    days_until_expiry: int


class ClientEmailResult(BaseModel):
    """Outcome of an e-mail to a client — always the truth.

    sent=True only when the provider accepted the message. reason is set when
    sent=False: email_disabled (sending is off in this installation),
    no_recipient (client has no e-mail), provider_error (provider refused).
    """
    queued: bool = False
    sent: bool
    status: str
    reason: Optional[str] = None
    recipient: Optional[str] = None
    notification_id: uuid.UUID
    message: str


_REASON_MESSAGES = {
    "email_disabled": "E-mail desligado nesta instalação: configure RESEND_ENABLED e RESEND_API_KEY.",
    "no_recipient": "O cliente não tem e-mail cadastrado.",
    "provider_error": "O provedor de e-mail recusou o envio. Tente novamente mais tarde.",
}


async def _load_client(db: AsyncSession, tenant_id: uuid.UUID, client_id: uuid.UUID):
    from app.models.operations import AccountingClient

    await ensure_client_in_tenant(db, tenant_id, client_id)
    return await db.scalar(
        select(AccountingClient).where(
            AccountingClient.id == client_id, AccountingClient.tenant_id == tenant_id
        )
    )


def _email_result(msg: NotificationMessage, ok_message: str) -> ClientEmailResult:
    sent = msg.status == "sent"
    return ClientEmailResult(
        sent=sent,
        status=msg.status,
        reason=None if sent else msg.error_message,
        recipient=msg.recipient or None,
        notification_id=msg.id,
        message=ok_message if sent else _REASON_MESSAGES.get(
            msg.error_message or "", "O e-mail não foi enviado."
        ),
    )


@router.post("/cert-expiry-warning", response_model=ClientEmailResult)
async def send_cert_expiry_warning(
    body: CertExpiryWarningRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ClientEmailResult:
    """Send the client an e-mail about a certificate that is about to expire.

    Recorded in notification_messages with the real outcome (sent / skipped /
    failed). The response never claims a delivery that did not happen.
    """
    from app.services.notification_engine import deliver_client_email

    _require_admin_or_owner(current_user)
    client = await _load_client(db, current_user.tenant_id, body.client_id)
    client_name = client.name if client else body.client_name

    days = body.days_until_expiry
    if days > 0:
        when = f"vence em {days} dia(s)"
    elif days == 0:
        when = "vence hoje"
    else:
        when = f"venceu há {-days} dia(s)"
    subject = f"Certificado digital '{body.cert_label}' {when}"
    text = (
        f"Olá {client_name},\n\n"
        f"O certificado digital \"{body.cert_label}\" {when}. "
        f"Sem ele não conseguimos emitir notas nem acessar os sistemas da Receita "
        f"em seu nome.\n\n"
        f"Por favor, providencie a renovação e nos envie o novo certificado.\n\n"
        f"Atenciosamente,\nSeu escritório contábil"
    )
    msg = await deliver_client_email(
        db,
        tenant_id=current_user.tenant_id,
        client_id=body.client_id,
        recipient=client.email if client else None,
        subject=subject,
        body=text,
    )
    await db.commit()

    logger.info(
        "cert_expiry_warning tenant=%s client=%s cert=%s days=%s status=%s reason=%s",
        current_user.tenant_id, body.client_id, body.cert_label, days,
        msg.status, msg.error_message,
    )
    return _email_result(msg, f"Aviso de vencimento enviado para {client_name}.")


# ─── Client reminders (cockpit / Modo Foco) ───────────────────────────────────

class ClientReminderRequest(BaseModel):
    kind: Literal["pending_documents", "payment", "custom"]
    message: Optional[str] = Field(default=None, max_length=5000)

    @model_validator(mode="after")
    def _custom_needs_message(self):
        if self.kind == "custom" and not (self.message or "").strip():
            raise ValueError("message é obrigatório quando kind='custom'")
        return self


_REMINDER_SUBJECTS = {
    "pending_documents": "Documentos pendentes",
    "payment": "Lembrete de pagamento",
    "custom": "Mensagem do seu escritório contábil",
}


async def _default_reminder_text(db: AsyncSession, tenant_id, client, kind: str) -> str:
    from app.core.config import settings
    from app.models.obligation import DocumentChecklistItem
    from app.models.operations import AccountReceivable

    greeting = f"Olá {client.name},\n\n"
    signature = "\n\nAtenciosamente,\nSeu escritório contábil"
    if kind == "pending_documents":
        names = (await db.execute(
            select(DocumentChecklistItem.document_name).where(
                DocumentChecklistItem.tenant_id == tenant_id,
                DocumentChecklistItem.client_id == client.id,
                DocumentChecklistItem.status == "pending",
            ).order_by(DocumentChecklistItem.competence_month)
        )).scalars().all()
        items = "\n".join(f"  • {n}" for n in dict.fromkeys(names))
        middle = (
            f"Ainda aguardamos os seguintes documentos:\n\n{items}\n\n"
            if items else "Ainda aguardamos o envio dos documentos deste mês.\n\n"
        )
        return (
            greeting + middle
            + f"Você pode enviá-los pelo portal: {settings.portal_url}/login" + signature
        )
    # payment
    open_items = (await db.execute(
        select(AccountReceivable).where(
            AccountReceivable.tenant_id == tenant_id,
            AccountReceivable.client_id == client.id,
            AccountReceivable.status.notin_(["paid", "cancelled"]),
        ).order_by(AccountReceivable.due_date)
    )).scalars().all()
    if open_items:
        lines = "\n".join(
            f"  • {r.description} — R$ {f'{r.amount:.2f}'.replace('.', ',')}"
            f" (vencimento {r.due_date.strftime('%d/%m/%Y')})"
            for r in open_items
        )
        middle = f"Constam em aberto as seguintes cobranças:\n\n{lines}\n\n"
    else:
        middle = "Este é um lembrete sobre os honorários do escritório.\n\n"
    return greeting + middle + "Se o pagamento já foi feito, desconsidere esta mensagem." + signature


@clients_router.post("/{client_id}/reminders", response_model=ClientEmailResult)
async def send_client_reminder(
    client_id: uuid.UUID,
    body: ClientReminderRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ClientEmailResult:
    """Send a reminder e-mail to one client and record it with its real outcome.

    kind=custom uses `message` as the body; the other kinds build the body from
    the client's pending documents / open receivables unless `message` is given.
    """
    from app.services.notification_engine import deliver_client_email

    client = await _load_client(db, current_user.tenant_id, client_id)
    text = (body.message or "").strip() or await _default_reminder_text(
        db, current_user.tenant_id, client, body.kind
    )
    msg = await deliver_client_email(
        db,
        tenant_id=current_user.tenant_id,
        client_id=client_id,
        recipient=client.email,
        subject=_REMINDER_SUBJECTS[body.kind],
        body=text,
    )
    await db.commit()
    logger.info(
        "client_reminder tenant=%s client=%s kind=%s status=%s reason=%s",
        current_user.tenant_id, client_id, body.kind, msg.status, msg.error_message,
    )
    return _email_result(msg, f"Lembrete enviado para {client.email}.")
