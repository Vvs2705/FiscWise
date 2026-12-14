"""Lote B: cobrança, planos e cota de IA.

PLA-01  checkout só de plano ativo e pago; webhook com plano legado não muda a
        conta (fica para revisão manual) e slug anual legado não vira só leitura.
SEC-M3  ativar e renovar só com pagamento aprovado; cobrança recusada vira
        past_due; mensal vencido (além da tolerância) volta ao Gratuito.
SEC-B8  valor zero/ausente ou moeda diferente de BRL é divergente.
SEC-B9  desconto de reconquista vencido não vale no webhook.
SEC-B11 rota /billing/webhooks/asaas não existe mais.
SEC-M1  superusuário por e-mail não vale em produção.
SEC-M4 + IA-01  cota de IA única (plans.max_ai_calls_month): chat, documentos
        e análises da calculadora contam juntos.
PLA-05  texto de bloqueio pela causa.
"""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.api.v1.endpoints import billing as billing_ep
from app.api.v1.endpoints.billing import montar_referencia
from app.core import plan_access
from app.core.config import settings
from app.core.pricing import valores_aceitos
from app.models.billing import BillingWebhookEvent, RetentionOffer, TenantSubscription
from app.models.calculator import AssistantRole, CalculatorSimulation, FiscalAssistantMessage, SimulationType
from app.models.plan import Plan
from app.services.catalog_cache import invalidate_plans
from app.services.oferta import STATUS_ENVIADA, preco_oferta
from tests.test_mp_troca_e_duplicados import fake  # noqa: F401
from tests.test_plan_enforcement import authed_client, premium_setup, register_client  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _cache_de_planos_limpo():
    invalidate_plans()
    yield
    invalidate_plans()


def _aware(dt):
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


async def _sub(db, plan, tenant, **kw):
    valores = dict(
        tenant_id=tenant.id, plan_id=plan.id, status="trialing", billing_cycle="mensal",
        amount=plan.price_monthly, billing_provider="mercadopago", currency="BRL",
        trial_ends_at=datetime.now(timezone.utc) + timedelta(days=5),
    )
    valores.update(kw)
    sub = TenantSubscription(**valores)
    db.add(sub)
    await db.commit()
    return sub


async def _eventos(db):
    return (await db.execute(select(BillingWebhookEvent))).scalars().all()


def _post(client, tipo, recurso, evento):
    return client.post(
        f"/api/v1/billing/webhook/mercadopago?data.id={recurso}&type={tipo}",
        json={"id": evento, "type": tipo, "data": {"id": recurso}},
    )


# ─── PLA-01 ──────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_checkout_rejeita_plano_inativo(test_db, premium_setup, authed_client, fake):  # noqa: F811
    _plan, _tenant, user = premium_setup
    test_db.add_all([
        Plan(id=uuid.uuid4(), slug="premium_anual", name="Premium Anual",
             price_monthly=Decimal("239.00"), active=False),
        Plan(id=uuid.uuid4(), slug="free", name="Gratuito", price_monthly=Decimal("0"), active=True),
    ])
    await test_db.commit()
    client = authed_client(user)

    for slug in ("premium_anual", "free"):
        r = client.post("/api/v1/billing/checkout", json={"plan_slug": slug, "ciclo": "mensal"})
        assert r.status_code == 400, (slug, r.text)
    assert fake.referencias == []


@pytest.mark.asyncio
async def test_webhook_plano_legado_nao_deixa_so_leitura(test_db, premium_setup, register_client, fake):  # noqa: F811
    plan, tenant, _ = premium_setup
    legado = Plan(id=uuid.uuid4(), slug="premium_anual", name="Premium Anual",
                  price_monthly=Decimal("239.00"), active=False)
    test_db.add(legado)
    await test_db.commit()
    sub = await _sub(test_db, plan, tenant)
    valor = sorted(valores_aceitos(legado.price_monthly, "anual"))[0]
    fake.pagamento = {
        "status": "approved", "transaction_amount": valor, "currency_id": "BRL",
        "external_reference": montar_referencia(sub.id, "premium_anual", "anual"),
    }

    r = _post(register_client, "payment", "5001", "n-legado")

    assert r.status_code == 200, r.text
    await test_db.refresh(sub)
    await test_db.refresh(tenant)
    assert sub.plan_id == plan.id and sub.status == "trialing"
    assert tenant.plan_slug == "premium"
    assert plan_access.acesso_expirado(tenant) is False
    evento = [e for e in await _eventos(test_db) if e.event_id == "n-legado"][0]
    assert "revisão manual" in (evento.error_message or "")


def test_slug_anual_legado_tem_o_nivel_do_plano():
    assert plan_access.has_plan("premium_anual", plan_access.PLAN_PREMIUM)
    assert plan_access.has_plan("intermediario_anual", plan_access.PLAN_INTERMEDIARIO)
    sub = SimpleNamespace(status="active", billing_provider=None, billing_cycle="mensal",
                          cancelled_at=None, current_period_end=None, trial_ends_at=None)
    assert plan_access.acesso_expirado(SimpleNamespace(plan_slug="intermediario_anual", subscription=sub)) is False


# ─── SEC-M3 ──────────────────────────────────────────────────────────────────

class _GatewayMensal:
    def __init__(self):
        self.preapproval: dict = {}
        self.autorizado: dict = {}
        self.cancelados: list[str] = []

    def configurado(self):
        return True

    async def obter_preapproval(self, _id):
        return self.preapproval

    async def obter_pagamento_autorizado(self, _id):
        return self.autorizado

    async def cancelar_assinatura(self, pre_id):
        self.cancelados.append(pre_id)
        return {"status": "cancelled"}


@pytest.fixture
def gw(monkeypatch):
    g = _GatewayMensal()
    monkeypatch.setattr(billing_ep, "gateway", g)
    monkeypatch.setattr(settings, "MERCADO_PAGO_WEBHOOK_SECRET", "", raising=False)
    return g


@pytest.mark.asyncio
async def test_autorizar_assinatura_sem_pagamento_nao_ativa(test_db, premium_setup, register_client, gw):  # noqa: F811
    plan, tenant, _ = premium_setup
    tenant.plan_slug = "free"
    sub = await _sub(test_db, plan, tenant)
    gw.preapproval = {
        "status": "authorized",
        "auto_recurring": {"transaction_amount": float(plan.price_monthly), "currency_id": "BRL"},
        "external_reference": montar_referencia(sub.id, "premium", "mensal"),
    }

    assert _post(register_client, "subscription_preapproval", "pre_x", "a1").status_code == 200
    await test_db.refresh(sub)
    await test_db.refresh(tenant)
    assert sub.status == "trialing"
    assert sub.provider_subscription_id == "pre_x"  # recorrência ligada, à espera do pagamento
    assert tenant.plan_slug == "free"

    gw.autorizado = {"preapproval_id": "pre_x", "transaction_amount": float(plan.price_monthly),
                     "currency_id": "BRL", "payment": {"status": "approved"}}
    assert _post(register_client, "subscription_authorized_payment", "9001", "a2").status_code == 200
    await test_db.refresh(sub)
    await test_db.refresh(tenant)
    assert sub.status == "active"
    assert _aware(sub.current_period_end) > datetime.now(timezone.utc) + timedelta(days=29)
    assert tenant.plan_slug == "premium"


@pytest.mark.asyncio
@pytest.mark.parametrize("status_anterior", ["cancelled", "suspended"])
async def test_assinar_de_novo_depois_de_cancelar_ativa_com_o_pagamento(
    test_db, premium_setup, register_client, gw, status_anterior,  # noqa: F811
):
    """Revisão da leva 1: quem cancelou (ou foi suspenso) e assina o mensal de
    novo volta a ter acesso quando a 1ª cobrança da recorrência nova é aprovada."""
    plan, tenant, _ = premium_setup
    tenant.plan_slug = "free"
    agora = datetime.now(timezone.utc)
    sub = await _sub(
        test_db, plan, tenant, status=status_anterior, provider_subscription_id="pre_antiga",
        cancelled_at=agora - timedelta(days=3), current_period_end=agora - timedelta(days=1),
    )
    gw.preapproval = {
        "status": "authorized",
        "auto_recurring": {"transaction_amount": float(plan.price_monthly), "currency_id": "BRL"},
        "external_reference": montar_referencia(sub.id, "premium", "mensal"),
    }
    assert _post(register_client, "subscription_preapproval", "pre_nova", "r1").status_code == 200
    gw.autorizado = {"preapproval_id": "pre_nova", "transaction_amount": float(plan.price_monthly),
                     "currency_id": "BRL", "payment": {"status": "approved"}}
    assert _post(register_client, "subscription_authorized_payment", "9101", "r2").status_code == 200
    await test_db.refresh(sub)
    await test_db.refresh(tenant)
    assert sub.status == "active"
    assert tenant.plan_slug == "premium"


@pytest.mark.asyncio
async def test_cobranca_da_recorrencia_cancelada_pelo_dono_nao_reativa(
    test_db, premium_setup, register_client, gw,  # noqa: F811
):
    plan, tenant, _ = premium_setup
    agora = datetime.now(timezone.utc)
    sub = await _sub(
        test_db, plan, tenant, status="cancelled", provider_subscription_id="pre_velha",
        cancelled_at=agora - timedelta(days=3), current_period_end=agora - timedelta(days=1),
    )
    gw.autorizado = {"preapproval_id": "pre_velha", "transaction_amount": float(plan.price_monthly),
                     "currency_id": "BRL", "payment": {"status": "approved"}}
    assert _post(register_client, "subscription_authorized_payment", "9102", "s1").status_code == 200
    await test_db.refresh(sub)
    assert sub.status == "cancelled"


@pytest.mark.asyncio
async def test_pagamento_antes_do_aviso_da_assinatura_ainda_ativa(test_db, premium_setup, register_client, gw):  # noqa: F811
    plan, tenant, _ = premium_setup
    sub = await _sub(test_db, plan, tenant)
    gw.preapproval = {
        "status": "authorized",
        "auto_recurring": {"transaction_amount": float(plan.price_monthly), "currency_id": "BRL"},
        "external_reference": montar_referencia(sub.id, "premium", "mensal"),
    }
    gw.autorizado = {"preapproval_id": "pre_y", "transaction_amount": float(plan.price_monthly),
                     "currency_id": "BRL", "payment": {"status": "approved"}}

    assert _post(register_client, "subscription_authorized_payment", "9002", "b1").status_code == 200
    await test_db.refresh(sub)
    assert sub.provider_subscription_id == "pre_y"
    assert sub.status == "active"


@pytest.mark.asyncio
async def test_cobranca_recusada_vira_past_due(test_db, premium_setup, register_client, gw):  # noqa: F811
    plan, tenant, _ = premium_setup
    agora = datetime.now(timezone.utc)
    sub = await _sub(test_db, plan, tenant, status="active", provider_subscription_id="pre_z",
                     current_period_end=agora + timedelta(hours=2), trial_ends_at=None)
    gw.autorizado = {"preapproval_id": "pre_z", "transaction_amount": float(plan.price_monthly),
                     "currency_id": "BRL", "status": "recycling", "payment": {"status": "rejected"}}

    assert _post(register_client, "subscription_authorized_payment", "9003", "c1").status_code == 200
    await test_db.refresh(sub)
    assert sub.status == "past_due"
    assert _aware(sub.current_period_end) < agora + timedelta(days=1)  # nada estendido


def test_mensal_vencido_alem_da_tolerancia_volta_ao_gratuito():
    agora = datetime.now(timezone.utc)

    def tenant(fim, status="active", provider="mercadopago"):
        sub = SimpleNamespace(status=status, billing_provider=provider, billing_cycle="mensal",
                              cancelled_at=None, current_period_end=fim, trial_ends_at=None)
        return SimpleNamespace(plan_slug="premium", subscription=sub)

    tol = timedelta(days=plan_access.TOLERANCIA_MENSAL_DIAS)
    assert plan_access.effective_plan_slug(tenant(agora - tol + timedelta(hours=1))) == "premium"
    assert plan_access.effective_plan_slug(tenant(agora - tol - timedelta(hours=1))) == plan_access.PLAN_FREE
    assert plan_access.effective_plan_slug(
        tenant(agora - tol - timedelta(hours=1), status="past_due")
    ) == plan_access.PLAN_FREE
    # Contrato manual não vence pelo período.
    manual = tenant(agora - timedelta(days=400), provider="manual")
    manual.plan_slug = "enterprise"
    assert plan_access.effective_plan_slug(manual) == "enterprise"


# ─── SEC-B8 ──────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_cobranca_de_valor_zero_nao_renova(test_db, premium_setup, register_client, gw):  # noqa: F811
    plan, tenant, _ = premium_setup
    agora = datetime.now(timezone.utc)
    sub = await _sub(test_db, plan, tenant, status="active", provider_subscription_id="pre_0",
                     current_period_end=agora + timedelta(days=1), trial_ends_at=None)
    gw.autorizado = {"preapproval_id": "pre_0", "transaction_amount": 0, "currency_id": "BRL",
                     "payment": {"status": "approved"}}

    assert _post(register_client, "subscription_authorized_payment", "9004", "d1").status_code == 200
    await test_db.refresh(sub)
    assert _aware(sub.current_period_end) < agora + timedelta(days=2)


@pytest.mark.asyncio
async def test_pagamento_em_outra_moeda_nao_ativa(test_db, premium_setup, register_client, fake):  # noqa: F811
    plan, tenant, _ = premium_setup
    sub = await _sub(test_db, plan, tenant, billing_cycle="anual")
    valor = sorted(valores_aceitos(plan.price_monthly, "anual"))[0]
    fake.pagamento = {
        "status": "approved", "transaction_amount": valor, "currency_id": "USD",
        "external_reference": montar_referencia(sub.id, "premium", "anual"),
    }
    assert _post(register_client, "payment", "5002", "e1").status_code == 200
    await test_db.refresh(sub)
    assert sub.status == "trialing"

    fake.pagamento["currency_id"] = "BRL"
    assert _post(register_client, "payment", "5003", "e2").status_code == 200
    await test_db.refresh(sub)
    assert sub.status == "active"


# ─── SEC-B9 ──────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_desconto_vencido_nao_vale_no_webhook(test_db, premium_setup, register_client, fake):  # noqa: F811
    plan, tenant, _ = premium_setup
    sub = await _sub(test_db, plan, tenant, billing_cycle="anual")
    oferta = RetentionOffer(
        tenant_id=tenant.id, status=STATUS_ENVIADA,
        sent_at=datetime.now(timezone.utc) - timedelta(days=9),
        expires_at=datetime.now(timezone.utc) - timedelta(days=2),
    )
    test_db.add(oferta)
    await test_db.commit()
    fake.pagamento = {
        "status": "approved", "transaction_amount": preco_oferta(plan.price_monthly)["anual_promo"],
        "currency_id": "BRL",
        "external_reference": montar_referencia(sub.id, "premium", "anual", oferta.id),
    }

    assert _post(register_client, "payment", "5004", "f1").status_code == 200
    await test_db.refresh(sub)
    await test_db.refresh(oferta)
    assert sub.status == "trialing"
    assert oferta.accepted_at is None


# ─── SEC-B11 + PLA-07 ────────────────────────────────────────────────────────

def test_rota_asaas_nao_existe(register_client):  # noqa: F811
    r = register_client.post("/api/v1/billing/webhooks/asaas", json={"event": "PAYMENT_CONFIRMED"})
    assert r.status_code == 404


# ─── SEC-M1 ──────────────────────────────────────────────────────────────────

def test_superusuario_por_email_nao_vale_em_producao(monkeypatch):
    monkeypatch.setattr(plan_access, "_SUPERUSER_EMAILS", frozenset({"equipe@fiscwise.test"}))
    monkeypatch.setattr(settings, "ENVIRONMENT", "production", raising=False)
    assert plan_access.resolve_plan("free", "equipe@fiscwise.test") == "free"
    monkeypatch.setattr(settings, "ENVIRONMENT", "development", raising=False)
    assert plan_access.resolve_plan("free", " Equipe@FiscWise.test ") == plan_access.PLAN_PREMIUM


# ─── SEC-M4 + IA-01 ──────────────────────────────────────────────────────────

async def _plano_ia(db, tenant, *, slug="intermediario", limite=2):
    db.add(Plan(id=uuid.uuid4(), slug=slug, name=slug.title(), price_monthly=Decimal("149.00"),
                active=True, max_ai_calls_month=limite, features={}))
    tenant.plan_slug = slug
    await db.commit()
    invalidate_plans()


@pytest.mark.asyncio
async def test_cota_do_chat_vem_do_plano(test_db, tenant_a):
    await _plano_ia(test_db, tenant_a, limite=3)
    test_db.add(FiscalAssistantMessage(tenant_id=tenant_a.id, role=AssistantRole.USER, content="oi"))
    await test_db.commit()
    assert await plan_access.check_chat_quota(tenant_a.id, "intermediario", test_db) == (True, 2)


@pytest.mark.asyncio
async def test_analise_da_calculadora_conta_e_para_sem_saldo(client_with_auth_a, monkeypatch):
    http, user, _client, db = client_with_auth_a
    await _plano_ia(db, user.tenant, limite=1)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test")
    corpo = {"monthly_revenue": "100000.00", "is_non_cumulative": False, "activity_description": "TI"}

    with patch("app.api.v1.endpoints.calculator.generate_pis_cofins_analysis",
               new_callable=AsyncMock, return_value="Análise") as ia:
        r1 = http.post("/api/v1/calculator/simulate-pis-cofins", json=corpo)
        r2 = http.post("/api/v1/calculator/simulate-pis-cofins", json=corpo)

    assert r1.status_code == 201 and r1.json()["ai_recommendation"] == "Análise"
    assert r2.status_code == 201 and r2.json()["ai_recommendation"] is None  # cálculo segue, IA não
    assert ia.await_count == 1
    assert await plan_access.count_ai_calls_this_month(db, user.tenant_id) == 1

    # O chat usa o mesmo saldo: acabou.
    r3 = http.post("/api/v1/calculator/chat", json={"content": "Qual o melhor regime?"})
    assert r3.status_code == 429
    assert "1 usos de IA" in r3.json()["detail"] or "1 uso" in r3.json()["detail"]


@pytest.mark.asyncio
async def test_simulacao_com_ia_conta_no_uso(test_db, tenant_a):
    test_db.add(CalculatorSimulation(
        tenant_id=tenant_a.id, simulation_type=SimulationType.ICMS, title="x",
        input_data={}, result_data={}, ai_recommendation="ok",
    ))
    test_db.add(CalculatorSimulation(
        tenant_id=tenant_a.id, simulation_type=SimulationType.ICMS, title="y",
        input_data={}, result_data={}, ai_recommendation=None,
    ))
    await test_db.commit()
    assert await plan_access.count_ai_calls_this_month(test_db, tenant_a.id) == 1


# ─── PLA-05 ──────────────────────────────────────────────────────────────────

def _t(status, **kw):
    agora = datetime.now(timezone.utc)
    valores = dict(status=status, billing_provider="mercadopago", billing_cycle="mensal",
                   cancelled_at=None, current_period_end=None, trial_ends_at=None)
    if status == "trialing":
        valores["trial_ends_at"] = agora - timedelta(days=1)
    valores.update(kw)
    return SimpleNamespace(plan_slug="premium", subscription=SimpleNamespace(**valores))


def test_motivo_do_bloqueio_pela_causa():
    agora = datetime.now(timezone.utc)
    velho = agora - timedelta(days=60)
    assert plan_access.motivo_bloqueio(_t("trialing")) == "teste_encerrado"
    assert plan_access.motivo_bloqueio(_t("past_due", current_period_end=velho)) == "pagamento_em_atraso"
    assert plan_access.motivo_bloqueio(_t("suspended")) == "assinatura_suspensa"
    assert plan_access.motivo_bloqueio(_t("active", billing_cycle="anual", current_period_end=velho)) == "periodo_encerrado"
    assert plan_access.motivo_bloqueio(_t("active", current_period_end=agora + timedelta(days=3))) is None

    from app.core.deps import acesso_expirado_detail

    assert "teste grátis acabou" in acesso_expirado_detail(_t("trialing"))
    assert "pagamento" in acesso_expirado_detail(_t("past_due", current_period_end=velho))
    assert "suspensa" in acesso_expirado_detail(_t("suspended"))
    assert "período pago" in acesso_expirado_detail(_t("active", billing_cycle="anual", current_period_end=velho))
    assert plan_access.info_teste(_t("suspended"))["motivo_bloqueio"] == "assinatura_suspensa"


# ─── SEC-B10 ─────────────────────────────────────────────────────────────────

from tests.test_portal_client_upload import portal_upload  # noqa: E402,F401
from tests.test_portal_magic_link import email_on  # noqa: E402,F401


async def _vence_o_teste(db, tenant):
    db.add(TenantSubscription(
        tenant_id=tenant.id, plan_id=uuid.uuid4(), status="trialing", currency="BRL",
        trial_ends_at=datetime.now(timezone.utc) - timedelta(days=2),
    ))
    tenant.plan_slug = "premium"
    await db.commit()
    await db.refresh(tenant, ["subscription"])  # sessão compartilhada do teste


@pytest.mark.asyncio
async def test_cliente_nao_envia_documento_com_conta_do_escritorio_vencida(portal_upload, test_db, tenant_a):  # noqa: F811
    http, *_ = portal_upload
    await _vence_o_teste(test_db, tenant_a)
    r = http.post("/api/v1/portal/my-documents", files={"file": ("x.pdf", b"%PDF-1.4 x", "application/pdf")})
    assert r.status_code == 402, r.text


@pytest.mark.asyncio
async def test_cliente_nao_envia_documento_sem_portal_no_plano(portal_upload, test_db, tenant_a):  # noqa: F811
    http, *_ = portal_upload
    test_db.add(Plan(id=uuid.uuid4(), slug="basico", name="Básico", price_monthly=Decimal("10"),
                     active=True, features={"portal_cliente": False}))
    tenant_a.plan_slug = "basico"
    await test_db.commit()
    invalidate_plans()
    r = http.post("/api/v1/portal/my-documents", files={"file": ("x.pdf", b"%PDF-1.4 x", "application/pdf")})
    assert r.status_code == 403, r.text
    assert r.headers.get("X-Error-Code") == "RECURSO_FORA_DO_PLANO"


@pytest.mark.asyncio
async def test_pedido_de_link_nao_envia_com_conta_vencida(client_with_auth_a, test_db, tenant_a, email_on):  # noqa: F811
    http, _, client_a, _ = client_with_auth_a
    http.post("/api/v1/portal/magic-link/request", json={"client_id": str(client_a.id)})
    email_on.reset_mock()
    await _vence_o_teste(test_db, tenant_a)
    http.headers.pop("Authorization")

    r = http.post("/api/v1/portal/magic-link/self-request", json={"email": client_a.email})
    assert r.status_code == 200
    email_on.assert_not_called()
