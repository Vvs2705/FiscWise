"""Contrato Enterprise (cobrança manual): nada do dono nem do Mercado Pago derruba.

1. O dono não cancela o contrato em um clique (o encerramento segue o contrato).
2. Estorno de um pagamento antigo do Mercado Pago não suspende o contrato.
3. A rota antiga POST /billing/subscription (dono gravava qualquer plano) não existe.
"""

import uuid
from datetime import datetime, timezone

import pytest

from app.api.v1.endpoints.billing import montar_referencia
from app.models.billing import TenantSubscription
from app.models.plan import Plan
from tests.test_mp_troca_e_duplicados import fake  # noqa: F401
from tests.test_plan_enforcement import authed_client, premium_setup, register_client  # noqa: F401

pytestmark = pytest.mark.integration


async def _contrato_manual(db, tenant_id):
    plan = Plan(id=uuid.uuid4(), slug=f"enterprise-{uuid.uuid4().hex[:6]}", name="Enterprise",
                price_monthly=None, features={"enterprise": True})
    db.add(plan)
    await db.flush()
    sub = TenantSubscription(tenant_id=tenant_id, plan_id=plan.id, currency="BRL",
                             status="active", billing_provider="manual")
    db.add(sub)
    await db.commit()
    return sub


@pytest.mark.asyncio
async def test_dono_nao_cancela_contrato_manual(client_with_auth_a):
    http, user, _client, db = client_with_auth_a
    sub = await _contrato_manual(db, user.tenant_id)

    r = http.post("/api/v1/billing/subscription/cancel")

    assert r.status_code == 409, r.text
    await db.refresh(sub)
    assert sub.status == "active"
    assert sub.cancelled_at is None


@pytest.mark.asyncio
async def test_rota_antiga_de_trocar_plano_nao_existe(client_with_auth_a):
    http, _user, _client, db = client_with_auth_a
    enterprise = Plan(id=uuid.uuid4(), slug="enterprise", name="Enterprise",
                      price_monthly=None, features={})
    db.add(enterprise)
    await db.commit()

    r = http.post("/api/v1/billing/subscription", json={"plan_id": str(enterprise.id)})

    assert r.status_code == 405, r.text


@pytest.mark.asyncio
async def test_estorno_antigo_nao_suspende_contrato_manual(test_db, premium_setup, register_client, fake):  # noqa: F811
    _plan, tenant, _ = premium_setup
    sub = await _contrato_manual(test_db, tenant.id)
    fake.pagamento = {
        "status": "refunded", "transaction_amount": 349.0,
        "external_reference": montar_referencia(sub.id, "premium", "anual"),
    }

    r = register_client.post(
        "/api/v1/billing/webhook/mercadopago?data.id=888&type=payment",
        json={"id": "n-9", "type": "payment", "data": {"id": "888"}},
    )

    assert r.status_code == 200, r.text
    await test_db.refresh(sub)
    assert sub.status == "active"
