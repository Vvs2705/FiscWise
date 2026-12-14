"""
Models Package for FiscWise

This module registers all SQLAlchemy models for the application.
Import this module to ensure all models are loaded for Alembic migrations.
"""

from app.models.base import Base, TenantBase
from app.models.tenant import Tenant, SubscriptionStatus
from app.models.user import User, UserRole
from app.models.audit import AuditEvent
from app.models.operations import (
    AccountReceivable,
    AccountingClient,
    ClientDocument,
    DeadlineItem,
    DigitalCertificate,
)
from app.models.obligation import (
    ObligationRule,
    ClientObligationProfile,
    ObligationInstance,
    DocumentChecklistItem,
)
from app.models.plan import Plan
from app.models.portal import PortalMagicToken
from app.models.team import TeamInvite
from app.models.notification import NotificationTemplate, NotificationMessage
from app.models.billing import TenantSubscription, BillingWebhookEvent, RetentionOffer
from app.models.whatsapp import WhatsAppConnection, WhatsAppInbox, WhatsAppMessage
from app.models.fiscal_monitor import FiscalMonitorSummary, FiscalNFe
from app.models.rag_fiscal import RagDocument
from app.models.ajustes_fiscais import FiscalAdjustmentRequest, FiscalCalendarAdjustment
from app.models.sync import SyncConflict, SyncDevice, SyncEvent
from app.models.api_webhooks import TenantApiKey, WebhookSubscription, WebhookDeliveryLog
from app.domain.certificados.models import CertificadoA1
from app.domain.invoices.models import InvoiceIssuer, Invoice, InvoiceEvent, InvoiceRejection
from app.domain.ecac.models import EcacProxy, EcacFiscalSituation, SerproCredencial
from app.domain.guias.models import TaxGuide
from app.domain.fiscal_mailbox.models import FiscalMailboxMessage
from app.domain.monthly_closing.models import MonthlyClosing
from app.models.background_job import BackgroundJob

# Export all models and enums for easy importing
__all__ = [
    "Base",
    "TenantBase",
    "Tenant",
    "SubscriptionStatus",
    "User",
    "UserRole",
    "TeamInvite",
    "AuditEvent",
    "AccountingClient",
    "DeadlineItem",
    "ClientDocument",
    "DigitalCertificate",
    "AccountReceivable",
    "ObligationRule",
    "ClientObligationProfile",
    "ObligationInstance",
    "DocumentChecklistItem",
    "Plan",
    "PortalMagicToken",
    "NotificationTemplate",
    "NotificationMessage",
    "TenantSubscription",
    "BillingWebhookEvent",
    "RetentionOffer",
    "WhatsAppConnection",
    "WhatsAppInbox",
    "WhatsAppMessage",
    "FiscalMonitorSummary",
    "FiscalNFe",
    "RagDocument",
    "FiscalAdjustmentRequest",
    "FiscalCalendarAdjustment",
    "TenantApiKey",
    "WebhookSubscription",
    "WebhookDeliveryLog",
    "CertificadoA1",
    "InvoiceIssuer",
    "Invoice",
    "InvoiceEvent",
    "InvoiceRejection",
    "EcacProxy",
    "EcacFiscalSituation",
    "SerproCredencial",
    "TaxGuide",
    "FiscalMailboxMessage",
    "MonthlyClosing",
    "SyncDevice",
    "SyncEvent",
    "SyncConflict",
    "BackgroundJob",
]
