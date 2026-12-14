"""Troca de plano: subir vale na hora; descer vale no fim do período pago.

- Mensal → plano mais barato no mensal: a mesma recorrência passa a cobrar o
  valor novo (PUT no Mercado Pago), nada é cobrado agora e o escritório segue
  no plano atual até a próxima cobrança (ou até a rotina horária).
- Pré-pago de um plano mais barato pago enquanto o atual vale: começa quando o
  período atual acaba e o período novo emenda nele.
- Contrato manual não troca pelo checkout (o pagamento ficaria sem efeito).
"""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
import pytest_asyncio

from app.api.v1.endpoints import billing as billing_ep
from app.api.v1.endpoints.billing import montar_referencia
from app.core.config import settings
from app.core.pricing import valores_aceitos
from app.models.billing import TenantSubscription
from app.models.plan import Plan
from app.models.tenant import Tenant
from app.services.troca_plano import aplicar_trocas_vencidas
from tests.test_plan_enforcement import authed_client, premium_setup, register_client  # noqa: F401


def _aware(dt):
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


class _FakeGateway:
    def __init__(self):
        self.referencias: list[str] = []
        self.cancelados: list[str] = []
        self.valores: list[tuple[str, float]] = []
        self.pagamento: dict = {}
        self.preapproval: dict = {}
        self.autorizado: dict = {}

    def configurado(self) -> bool:
        return True

    async def criar_assinatura(self, *, referencia, **_):
        self.referencias.append(referencia)
        return {"tipo": "assinatura", "id": "pre_novo", "init_point": "https://mp/pre"}

    async def criar_cobranca_unica(self, *, referencia, **_):
        self.referencias.append(referencia)
        return {"tipo": "cobranca_unica", "id": "pref_1", "init_point": "https://mp/pref"}

    async def atualizar_valor_assinatura(self, preapproval_id, valor):
        self.valores.append((preapproval_id, float(valor)))
        return {"id": preapproval_id}

    async def cancelar_assinatura(self, preapproval_id):
        self.cancelados.append(preapproval_id)
        return {"status": "cancelled"}

    async def obter_pagamento(self, _id):
        return self.pagamento

    async def obter_preapproval(self, _id):
        return self.preapproval

    async def obter_pagamento_autorizado(self, _id):
        return self.autorizado


@pytest.fixture
def fake(monkeypatch):
    gw = _FakeGateway()
    monkeypatch.setattr(billing_ep, "gateway", gw)
    monkeypatch.setattr(settings, "MERCADO_PAGO_WEBHOOK_SECRET", "", raising=False)
    monkeypatch.setattr(settings, "PAGAMENTOS_GO_LIVE", True, raising=False)
    return gw


@pytest_asyncio.fixture
async def intermediario(test_db):
    plano = Plan(
        id=uuid.uuid4(), slug="intermediario", name="Intermediário",
        price_monthly=Decimal("149.00"), active=True, max_clients=80, max_users=5,
    )
    test_db.add(plano)
    await test_db.commit()
    return plano


async def _assinatura(test_db, plan, tenant, *, ciclo="mensal", dias=20, provider="mercadopago",
                      pre="pre_antigo"):
    agora = datetime.now(timezone.utc)
    sub = TenantSubscription(
        tenant_id=tenant.id, plan_id=plan.id, status="active",
        billing_cycle=ciclo, amount=plan.price_monthly,
        provider_subscription_id=pre if ciclo == "mensal" else None,
        billing_provider=provider,
        current_period_start=agora - timedelta(days=30 - dias),
        current_period_end=agora + timedelta(days=dias),
    )
    test_db.add(sub)
    tenant.plan_slug = plan.slug
    await test_db.commit()
    return sub


@pytest.mark.asyncio
async def test_mensal_agenda_troca_para_plano_mais_barato(
    test_db, premium_setup, intermediario, authed_client, fake,  # noqa: F811
):
    plan, tenant, user = premium_setup
    sub = await _assinatura(test_db, plan, tenant)
    client = authed_client(user)

    resp = client.post("/api/v1/billing/subscription/troca", json={"plan_slug": "intermediario"})
    assert resp.status_code == 200, resp.text
    dados = resp.json()
    assert dados["pending_plan_slug"] == "intermediario"
    assert dados["pending_cancelavel"] is True
    assert fake.valores == [("pre_antigo", 149.0)]

    await test_db.refresh(sub)
    await test_db.refresh(tenant)
    assert sub.plan_id == plan.id  # segue no Premium até o fim do período
    assert tenant.plan_slug == "premium"
    assert _aware(sub.pending_change_at) == _aware(sub.current_period_end)

    # GET mostra a troca agendada.
    resp = client.get("/api/v1/billing/subscription")
    assert resp.json()["pending_plan_name"] == "Intermediário"


@pytest.mark.asyncio
async def test_troca_recusa_upgrade_e_checkout_mensal_mais_barato(
    test_db, premium_setup, intermediario, authed_client, fake,  # noqa: F811
):
    plan, tenant, user = premium_setup
    await _assinatura(test_db, intermediario, tenant)
    client = authed_client(user)

    # Subir de plano é pelo checkout (vale na hora), não pela troca agendada.
    resp = client.post("/api/v1/billing/subscription/troca", json={"plan_slug": "premium"})
    assert resp.status_code == 409
    resp = client.post("/api/v1/billing/checkout", json={
        "plan_slug": "premium", "ciclo": "mensal", "metodo": "cartao",
    })
    assert resp.status_code == 201, resp.text
    assert fake.valores == []


@pytest.mark.asyncio
async def test_checkout_mensal_de_plano_mais_barato_manda_para_a_troca(
    test_db, premium_setup, intermediario, authed_client, fake,  # noqa: F811
):
    plan, tenant, user = premium_setup
    await _assinatura(test_db, plan, tenant)
    resp = authed_client(user).post("/api/v1/billing/checkout", json={
        "plan_slug": "intermediario", "ciclo": "mensal", "metodo": "cartao",
    })
    assert resp.status_code == 409
    assert resp.headers.get("X-Error-Code") == "TROCA_AGENDADA"
    assert fake.referencias == []


@pytest.mark.asyncio
async def test_prepago_em_curso_nao_abre_mensal_mais_barato(
    test_db, premium_setup, intermediario, authed_client, fake,  # noqa: F811
):
    plan, tenant, user = premium_setup
    await _assinatura(test_db, plan, tenant, ciclo="anual", dias=200)
    client = authed_client(user)
    resp = client.post("/api/v1/billing/checkout", json={
        "plan_slug": "intermediario", "ciclo": "mensal", "metodo": "cartao",
    })
    assert resp.status_code == 409
    assert resp.headers.get("X-Error-Code") == "PERIODO_PREPAGO_EM_CURSO"
    # Pré-pago do plano mais barato pode ser comprado (começa no fim do atual).
    resp = client.post("/api/v1/billing/checkout", json={
        "plan_slug": "intermediario", "ciclo": "anual", "metodo": "pix",
    })
    assert resp.status_code == 201, resp.text
    # E a troca agendada não vale para pré-pago.
    resp = client.post("/api/v1/billing/subscription/troca", json={"plan_slug": "intermediario"})
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_contrato_manual_nao_troca_pelo_checkout(
    test_db, premium_setup, intermediario, authed_client, fake,  # noqa: F811
):
    plan, tenant, user = premium_setup
    sub = await _assinatura(test_db, plan, tenant, provider="manual", pre=None)
    sub.current_period_end = None
    await test_db.commit()
    client = authed_client(user)
    for url, body in (
        ("/api/v1/billing/checkout", {"plan_slug": "intermediario", "ciclo": "anual", "metodo": "pix"}),
        ("/api/v1/billing/subscription/troca", {"plan_slug": "intermediario"}),
    ):
        resp = client.post(url, json=body)
        assert resp.status_code == 409, resp.text
        assert "contrato" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_cobranca_com_valor_novo_aplica_a_troca(
    test_db, premium_setup, intermediario, authed_client, register_client, fake,  # noqa: F811
):
    plan, tenant, user = premium_setup
    sub = await _assinatura(test_db, plan, tenant, dias=1)
    sub.current_period_end = datetime.now(timezone.utc) + timedelta(days=3)
    await test_db.commit()
    assert authed_client(user).post(
        "/api/v1/billing/subscription/troca", json={"plan_slug": "intermediario"}
    ).status_code == 200

    # O aviso do PUT (preapproval com o valor novo) não vira revisão manual.
    fake.preapproval = {
        "status": "authorized",
        "auto_recurring": {"transaction_amount": 149.0, "currency_id": "BRL"},
        "external_reference": montar_referencia(sub.id, "premium", "mensal"),
    }
    resp = register_client.post(
        "/api/v1/billing/webhook/mercadopago",
        json={"id": "evt-put", "type": "preapproval", "data": {"id": "pre_antigo"}},
    )
    assert resp.status_code == 200
    await test_db.refresh(sub)
    assert sub.pending_plan_id == intermediario.id

    fake.autorizado = {
        "preapproval_id": "pre_antigo", "status": "processed",
        "transaction_amount": 149.0, "currency_id": "BRL", "payment": {"status": "approved"},
    }
    resp = register_client.post(
        "/api/v1/billing/webhook/mercadopago",
        json={"id": "evt-cob", "type": "subscription_authorized_payment", "data": {"id": "9001"}},
    )
    assert resp.status_code == 200, resp.text
    await test_db.refresh(sub)
    await test_db.refresh(tenant)
    assert sub.plan_id == intermediario.id
    assert sub.amount == Decimal("149.00")
    assert sub.pending_plan_id is None
    assert tenant.plan_slug == "intermediario"
    assert _aware(sub.current_period_end) > datetime.now(timezone.utc) + timedelta(days=29)


@pytest.mark.asyncio
async def test_rotina_aplica_troca_vencida_e_desfazer_volta_o_valor(
    test_db, premium_setup, intermediario, authed_client, fake,  # noqa: F811
):
    plan, tenant, user = premium_setup
    sub = await _assinatura(test_db, plan, tenant)
    client = authed_client(user)
    assert client.post("/api/v1/billing/subscription/troca", json={"plan_slug": "intermediario"}).status_code == 200

    # Desfazer: a recorrência volta ao valor do Premium.
    resp = client.delete("/api/v1/billing/subscription/troca")
    assert resp.status_code == 200, resp.text
    assert resp.json()["pending_plan_slug"] is None
    assert fake.valores[-1] == ("pre_antigo", float(plan.price_monthly))

    # Agenda de novo e a data passa: a rotina horária aplica.
    assert client.post("/api/v1/billing/subscription/troca", json={"plan_slug": "intermediario"}).status_code == 200
    antes = await aplicar_trocas_vencidas(test_db, datetime.now(timezone.utc))
    assert antes == {"aplicadas": 0}
    depois = await aplicar_trocas_vencidas(test_db, datetime.now(timezone.utc) + timedelta(days=21))
    assert depois == {"aplicadas": 1}
    await test_db.refresh(sub)
    t = await test_db.get(Tenant, tenant.id)
    await test_db.refresh(t)
    assert sub.plan_id == intermediario.id
    assert t.plan_slug == "intermediario"


@pytest.mark.asyncio
async def test_prepago_mais_barato_comeca_no_fim_do_periodo(
    test_db, premium_setup, intermediario, register_client, fake,  # noqa: F811
):
    plan, tenant, _ = premium_setup
    sub = await _assinatura(test_db, plan, tenant, dias=20)
    fim_premium = _aware(sub.current_period_end)
    valor = sorted(valores_aceitos(intermediario.price_monthly, "anual"))[0]
    fake.pagamento = {
        "status": "approved", "transaction_amount": valor, "currency_id": "BRL",
        "external_reference": montar_referencia(sub.id, "intermediario", "anual"),
    }
    resp = register_client.post(
        "/api/v1/billing/webhook/mercadopago?data.id=4242&type=payment",
        json={"id": "n-anual", "type": "payment", "data": {"id": "4242"}},
    )
    assert resp.status_code == 200, resp.text
    await test_db.refresh(sub)
    await test_db.refresh(tenant)
    assert fake.cancelados == ["pre_antigo"]  # o mensal do Premium para de cobrar
    assert sub.plan_id == plan.id and tenant.plan_slug == "premium"
    assert sub.pending_plan_id == intermediario.id
    assert _aware(sub.pending_change_at) == fim_premium
    assert _aware(sub.current_period_end) == fim_premium + timedelta(days=360)

    # Subir de plano depois disso vale na hora e descarta a troca agendada.
    valor_p = sorted(valores_aceitos(plan.price_monthly, "trimestral"))[0]
    fake.pagamento = {
        "status": "approved", "transaction_amount": valor_p, "currency_id": "BRL",
        "external_reference": montar_referencia(sub.id, "premium", "trimestral"),
    }
    resp = register_client.post(
        "/api/v1/billing/webhook/mercadopago?data.id=4243&type=payment",
        json={"id": "n-tri", "type": "payment", "data": {"id": "4243"}},
    )
    assert resp.status_code == 200, resp.text
    await test_db.refresh(sub)
    assert sub.pending_plan_id is None
    assert sub.plan_id == plan.id
