"""Troca de plano: quando um plano mais barato passa a valer.

Regra (igual à da maior parte dos SaaS por assinatura):
- Subir de plano vale na hora, com o pagamento confirmado (checkout).
- Descer de plano vale no fim do período já pago. Até lá o escritório segue
  com tudo do plano atual; nada é devolvido nem cobrado em dobro.

A troca agendada fica em tenant_subscriptions (pending_plan_id,
pending_billing_cycle, pending_change_at). Quem aplica:
- a cobrança mensal que chega com o valor do plano novo (billing.py); ou
- a rotina horária `aplicar_trocas_vencidas`, quando a data passa.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.billing import TenantSubscription
from app.models.plan import Plan
from app.models.tenant import SubscriptionStatus, Tenant

logger = logging.getLogger(__name__)

# Período que termina em até 2 dias não vale uma troca agendada: o cliente
# perderia no máximo esse resto, e assim o mensal pode começar já.
FOLGA_TROCA_DIAS = 2


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def preco(plano: Optional[Plan]) -> Optional[Decimal]:
    if plano is None or plano.price_monthly is None:
        return None
    return Decimal(str(plano.price_monthly))


def eh_downgrade(atual: Optional[Plan], alvo: Optional[Plan]) -> bool:
    """O plano alvo custa menos por mês que o atual (os dois com preço)."""
    p_atual, p_alvo = preco(atual), preco(alvo)
    return p_atual is not None and p_alvo is not None and p_alvo < p_atual


def periodo_pago_em_curso(sub: Optional[TenantSubscription], agora: Optional[datetime] = None) -> bool:
    """Assinatura paga, ativa e com mais de FOLGA_TROCA_DIAS de período pela frente."""
    if sub is None or sub.status != "active" or sub.billing_provider != "mercadopago":
        return False
    fim = _aware(sub.current_period_end)
    agora = agora or datetime.now(timezone.utc)
    return fim is not None and fim > agora + timedelta(days=FOLGA_TROCA_DIAS)


def limpar_troca(sub: TenantSubscription) -> None:
    sub.pending_plan_id = None
    sub.pending_billing_cycle = None
    sub.pending_change_at = None


async def aplicar_troca(db: AsyncSession, sub: TenantSubscription) -> Optional[Plan]:
    """Aplica a troca agendada: o plano novo vira o plano da assinatura.

    O escritório só muda de plano se a assinatura estiver ativa (suspensa ou
    cancelada já está sem acesso pago; o plano novo vale quando voltar).
    """
    if sub.pending_plan_id is None:
        return None
    plano = (
        await db.execute(select(Plan).where(Plan.id == sub.pending_plan_id))
    ).scalar_one_or_none()
    ciclo = sub.pending_billing_cycle
    limpar_troca(sub)
    if plano is None:
        return None
    sub.plan_id = plano.id
    sub.amount = plano.price_monthly
    if ciclo:
        sub.billing_cycle = ciclo
    if sub.status == "active":
        tenant = (
            await db.execute(select(Tenant).where(Tenant.id == sub.tenant_id))
        ).scalar_one_or_none()
        if tenant is not None:
            tenant.plan_slug = plano.slug
            tenant.subscription_status = SubscriptionStatus.ACTIVE
    logger.info("troca_de_plano_aplicada sub=%s plano=%s", sub.id, plano.slug)
    return plano


async def aplicar_trocas_vencidas(db: AsyncSession, agora: Optional[datetime] = None) -> dict:
    """Rotina horária: aplica as trocas cuja data já chegou."""
    agora = agora or datetime.now(timezone.utc)
    subs = (
        await db.execute(
            select(TenantSubscription).where(
                and_(
                    TenantSubscription.pending_plan_id.is_not(None),
                    TenantSubscription.pending_change_at.is_not(None),
                    TenantSubscription.pending_change_at <= agora,
                )
            )
        )
    ).scalars().all()
    aplicadas = 0
    for sub in subs:
        if await aplicar_troca(db, sub) is not None:
            aplicadas += 1
    await db.commit()
    return {"aplicadas": aplicadas}
