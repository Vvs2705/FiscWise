"""Tests for plan access rules and admin plan operations."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.api.v1.endpoints import admin
from app.core import plan_access
from app.core.plan_access import (
    PLAN_ENTERPRISE,
    PLAN_FREE,
    PLAN_INTERMEDIARIO,
    PLAN_PREMIUM,
    check_chat_quota,
    has_plan,
    require_plan,
    resolve_plan,
)
from app.models.billing import TenantSubscription
from app.models.calculator import AssistantRole, FiscalAssistantMessage
from app.models.plan import Plan
from app.models.tenant import SubscriptionStatus


def _request_from(ip: str = "127.0.0.1"):
    return SimpleNamespace(headers={}, client=SimpleNamespace(host=ip))


def _bearer(token: str) -> HTTPAuthorizationCredentials:
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


def test_unknown_or_missing_plan_is_treated_as_free_access():
    assert has_plan(None, PLAN_INTERMEDIARIO) is False
    assert has_plan("plano-inexistente", PLAN_INTERMEDIARIO) is False

    with pytest.raises(HTTPException) as exc_info:
        require_plan("plano-inexistente", PLAN_INTERMEDIARIO, "Chat fiscal")

    assert exc_info.value.status_code == 403
    assert "Intermedi" in exc_info.value.detail


def test_configured_superuser_email_resolves_to_premium(monkeypatch):
    monkeypatch.setattr(
        plan_access,
        "_SUPERUSER_EMAILS",
        frozenset({"owner@fiscwise.test"}),
    )

    assert resolve_plan(PLAN_FREE, "owner@fiscwise.test") == PLAN_PREMIUM
    assert resolve_plan(PLAN_INTERMEDIARIO, "normal@fiscwise.test") == PLAN_INTERMEDIARIO


@pytest.mark.asyncio
async def test_chat_quota_counts_only_current_month_user_messages(test_db, tenant_a):
    old_message = FiscalAssistantMessage(
        tenant_id=tenant_a.id,
        role=AssistantRole.USER,
        content="Mensagem de mes anterior",
        created_at=plan_access.datetime.now(plan_access.timezone.utc).replace(month=1, day=1),
    )
    assistant_message = FiscalAssistantMessage(
        tenant_id=tenant_a.id,
        role=AssistantRole.ASSISTANT,
        content="Resposta nao conta na franquia",
    )
    current_user_message = FiscalAssistantMessage(
        tenant_id=tenant_a.id,
        role=AssistantRole.USER,
        content="Mensagem atual",
    )
    test_db.add_all([old_message, assistant_message, current_user_message])
    # A cota vem do catálogo (plans.max_ai_calls_month), não de um número fixo.
    test_db.add(Plan(id=uuid.uuid4(), slug=PLAN_INTERMEDIARIO, name="Intermediário",
                     price_monthly=Decimal("149.00"), active=True, max_ai_calls_month=20))
    await test_db.commit()
    from app.services.catalog_cache import invalidate_plans

    invalidate_plans()

    has_quota, remaining = await check_chat_quota(
        tenant_a.id,
        PLAN_INTERMEDIARIO,
        test_db,
    )

    assert has_quota is True
    assert remaining == 19


@pytest.mark.asyncio
async def test_verify_admin_token_rejects_when_admin_operations_disabled(monkeypatch):
    monkeypatch.setattr(admin, "ADMIN_OPERATIONS_ALLOWED", False)
    monkeypatch.setattr(admin, "ADMIN_TOKEN", "secret-token")

    with pytest.raises(HTTPException) as exc_info:
        await admin.verify_admin_token(
            credentials=_bearer("secret-token"),
            request=_request_from(),
        )

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "Operações de admin desligadas nesta instalação."


@pytest.mark.asyncio
async def test_verify_admin_token_rejects_invalid_token_with_401(monkeypatch):
    monkeypatch.setattr(admin, "ADMIN_OPERATIONS_ALLOWED", True)
    monkeypatch.setattr(admin, "ADMIN_TOKEN", "secret-token")

    with pytest.raises(HTTPException) as exc_info:
        await admin.verify_admin_token(
            credentials=_bearer("wrong-token"),
            request=_request_from(),
        )

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Token de admin inválido."


@pytest.mark.asyncio
async def test_set_plan_by_email_updates_user_tenant_plan(test_db, user_a, tenant_a):
    tenant_a.plan_slug = PLAN_FREE
    await test_db.commit()

    response = await admin.set_plan_by_email(
        body=admin.SetPlanRequest(email=user_a.email, plan_slug=PLAN_PREMIUM),
        request=_request_from(),
        token="already-verified-token",
        db=test_db,
    )

    assert response["status"] == "updated"
    assert response["email"] == user_a.email
    assert response["old_plan"] == PLAN_FREE
    assert response["new_plan"] == PLAN_PREMIUM


def test_enterprise_has_everything_premium_has():
    assert has_plan(PLAN_ENTERPRISE, PLAN_PREMIUM) is True
    assert has_plan(PLAN_ENTERPRISE, PLAN_INTERMEDIARIO) is True
    require_plan(PLAN_ENTERPRISE, PLAN_PREMIUM, "Exportação de relatório PDF")


@pytest.mark.asyncio
async def test_enterprise_chat_is_unlimited(test_db, tenant_a):
    has_quota, remaining = await check_chat_quota(tenant_a.id, PLAN_ENTERPRISE, test_db)
    assert has_quota is True
    assert remaining is None


def test_enterprise_with_active_manual_contract_is_not_read_only():
    sub = SimpleNamespace(status="active", billing_provider="manual", billing_cycle="mensal",
                          cancelled_at=None, current_period_end=None, trial_ends_at=None)
    tenant = SimpleNamespace(plan_slug=PLAN_ENTERPRISE, subscription=sub)
    assert plan_access.effective_plan_slug(tenant) == PLAN_ENTERPRISE
    assert plan_access.acesso_expirado(tenant) is False


async def _sub_em_teste(db, tenant_id, **kw):
    enterprise = Plan(id=uuid.uuid4(), slug="enterprise", name="Enterprise",
                      price_monthly=None, features={"enterprise": True})
    teste = Plan(id=uuid.uuid4(), slug=f"premium-{uuid.uuid4().hex[:6]}", name="Premium",
                 price_monthly=Decimal("349.00"), features={})
    db.add_all([enterprise, teste])
    await db.flush()
    dados = dict(status="trialing", trial_ends_at=datetime.now(timezone.utc) - timedelta(days=1))
    dados.update(kw)
    sub = TenantSubscription(tenant_id=tenant_id, plan_id=teste.id, currency="BRL", **dados)
    db.add(sub)
    await db.commit()
    return sub, enterprise


@pytest.mark.asyncio
async def test_set_plan_enterprise_activates_manual_contract(test_db, user_a, tenant_a):
    sub, enterprise = await _sub_em_teste(test_db, tenant_a.id)

    response = await admin.set_plan_by_email(
        body=admin.SetPlanRequest(email=user_a.email, plan_slug=PLAN_ENTERPRISE),
        request=_request_from(),
        token="already-verified-token",
        db=test_db,
    )

    assert response["new_plan"] == PLAN_ENTERPRISE
    await test_db.refresh(sub)
    assert sub.status == "active"
    assert sub.billing_provider == "manual"
    assert sub.plan_id == enterprise.id
    await test_db.refresh(tenant_a)
    assert tenant_a.subscription_status == SubscriptionStatus.ACTIVE
    # Teste grátis já vencido não derruba o contrato.
    assert plan_access.effective_plan_slug(tenant_a, sub) == PLAN_ENTERPRISE


@pytest.mark.asyncio
async def test_set_plan_enterprise_refuses_active_paid_subscription(test_db, user_a, tenant_a):
    sub, _ = await _sub_em_teste(test_db, tenant_a.id, status="active",
                                 billing_provider="mercadopago", trial_ends_at=None,
                                 provider_subscription_id="pre_vivo")

    with pytest.raises(HTTPException) as exc_info:
        await admin.set_plan_by_email(
            body=admin.SetPlanRequest(email=user_a.email, plan_slug=PLAN_ENTERPRISE),
            request=_request_from(),
            token="already-verified-token",
            db=test_db,
        )

    assert exc_info.value.status_code == 409
    await test_db.refresh(sub)
    assert sub.billing_provider == "mercadopago"


@pytest.mark.asyncio
async def test_set_plan_enterprise_refuses_paused_recurring_charge(test_db, user_a, tenant_a):
    """Recorrência pausada ainda pode voltar a cobrar: precisa ser cancelada antes."""
    await _sub_em_teste(test_db, tenant_a.id, status="suspended",
                        billing_provider="mercadopago", trial_ends_at=None,
                        provider_subscription_id="pre_pausado")

    with pytest.raises(HTTPException) as exc_info:
        await admin.set_plan_by_email(
            body=admin.SetPlanRequest(email=user_a.email, plan_slug=PLAN_ENTERPRISE),
            request=_request_from(),
            token="already-verified-token",
            db=test_db,
        )

    assert exc_info.value.status_code == 409


@pytest.mark.asyncio
async def test_set_plan_enterprise_unlinks_finished_mercadopago_charge(test_db, user_a, tenant_a):
    """Cobrança antiga já encerrada: o contrato apaga o vínculo com o Mercado Pago."""
    sub, _ = await _sub_em_teste(
        test_db, tenant_a.id, status="active", billing_provider="mercadopago",
        trial_ends_at=None, provider_subscription_id="pre_antigo",
        cancelled_at=datetime.now(timezone.utc) - timedelta(days=40),
        current_period_end=datetime.now(timezone.utc) - timedelta(days=10),
        amount=Decimal("349.00"),
    )

    await admin.set_plan_by_email(
        body=admin.SetPlanRequest(email=user_a.email, plan_slug=PLAN_ENTERPRISE),
        request=_request_from(),
        token="already-verified-token",
        db=test_db,
    )

    await test_db.refresh(sub)
    assert sub.billing_provider == "manual"
    assert sub.provider_subscription_id is None
    assert sub.amount is None
    assert sub.cancelled_at is None
    assert sub.current_period_end is None


@pytest.mark.asyncio
async def test_set_plan_by_email_rejects_invalid_plan_slug(test_db, user_a):
    with pytest.raises(HTTPException) as exc_info:
        await admin.set_plan_by_email(
            body=admin.SetPlanRequest(email=user_a.email, plan_slug="plano-inexistente"),
            request=_request_from(),
            token="already-verified-token",
            db=test_db,
        )

    assert exc_info.value.status_code == 422
    assert "plan_slug inválido" in exc_info.value.detail


@pytest.mark.asyncio
async def test_set_plan_by_email_acha_o_usuario_sem_diferenciar_maiusculas(test_db, user_a, tenant_a):
    """PLA-06: o e-mail digitado na ativação do Enterprise pode vir com maiúsculas."""
    response = await admin.set_plan_by_email(
        body=admin.SetPlanRequest(email=f"  {user_a.email.upper()} ", plan_slug=PLAN_PREMIUM),
        request=_request_from(),
        token="already-verified-token",
        db=test_db,
    )
    assert response["new_plan"] == PLAN_PREMIUM
    assert response["tenant_id"] == str(tenant_a.id)
