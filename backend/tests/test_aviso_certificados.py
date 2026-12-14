"""Aviso por e-mail de certificado perto de vencer (CER-03, Lote N4).

- Um resumo por escritório, ao dono e aos administradores ativos.
- Marcos de 30 e de 15 dias, cada um avisado uma vez por certificado.
- Entram o cofre A1 e os vencimentos registrados à mão; bloqueado, revogado,
  vencido ou longe do vencimento ficam de fora.
- Sem envio (Resend desligado) a marca é desfeita e o próximo tick tenta de novo.
- Conta só leitura (teste vencido) não recebe.
"""

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core.security import get_password_hash
from app.domain.certificados.models import CertificadoA1
from app.models.billing import TenantSubscription
from app.models.operations import AccountingClient, DigitalCertificate
from app.models.user import User, UserRole
from app.services import email_service
from app.services.aviso_certificados import render_aviso_certificados_email
from app.services.scheduler import avisar_certificados_vencendo_scheduled
from tests.test_plan_enforcement import premium_setup  # noqa: F401

# 08:00 em Brasília de 14/12/2026.
AGORA = datetime(2026, 12, 14, 11, 0, tzinfo=timezone.utc)
HOJE = date(2026, 12, 14)


def _cliente(tenant, nome="Padaria Exemplo"):
    return AccountingClient(
        id=uuid.uuid4(), tenant_id=tenant.id, name=nome,
        document="76069336914468", entity_type="pj",
        tax_regime="simples_nacional", status="active",
    )


def _registro(tenant, cliente, dias, **extra):
    return DigitalCertificate(
        id=uuid.uuid4(), tenant_id=tenant.id, client_id=cliente.id,
        label=extra.pop("label", "e-CNPJ"), certificate_type=extra.pop("tipo", "a3"),
        valid_until=HOJE + timedelta(days=dias), status=extra.pop("status", "valid"),
        **extra,
    )


def _cofre(tenant, dias, status="valido", client_id=None):
    fim = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc) + timedelta(days=dias)
    return CertificadoA1(
        id=uuid.uuid4(), tenant_id=tenant.id,
        escopo="cliente" if client_id else "escritorio", client_id=client_id,
        titular_nome="ESCRITORIO EXEMPLO LTDA", emissor="AC Teste",
        numero_serie=uuid.uuid4().hex, thumbprint_sha256=uuid.uuid4().hex + uuid.uuid4().hex,
        valido_de=fim - timedelta(days=365), valido_ate=fim,
        pfx_cifrado=b"x", senha_cifrada=b"x", status=status,
    )


@pytest.fixture
def enviados(monkeypatch):
    lista = []

    async def fake_send(to, subject, html, idempotency_key=None):
        lista.append({"to": to, "subject": subject, "html": html, "key": idempotency_key})
        return True

    monkeypatch.setattr(email_service, "send_email", fake_send)
    return lista


@pytest.mark.asyncio
async def test_resumo_por_escritorio_com_marcos(test_db, premium_setup, enviados):  # noqa: F811
    plan, tenant, dono = premium_setup
    cliente = _cliente(tenant)
    test_db.add(cliente)
    await test_db.flush()
    admin = User(
        id=uuid.uuid4(), tenant_id=tenant.id, email="admin@premium.com",
        hashed_password=get_password_hash("Password123!"), role=UserRole.ADMIN, is_active=True,
    )
    membro = User(
        id=uuid.uuid4(), tenant_id=tenant.id, email="membro@premium.com",
        hashed_password=get_password_hash("Password123!"), role=UserRole.MEMBER, is_active=True,
    )
    test_db.add_all([
        admin, membro,
        _registro(tenant, cliente, 25, label="e-CNPJ A3 da padaria"),
        _cofre(tenant, 10),
        # Fora: longe, vencido, bloqueado, revogado.
        _registro(tenant, cliente, 45, label="longe"),
        _registro(tenant, cliente, -1, label="vencido"),
        _registro(tenant, cliente, 5, label="bloqueado", bloqueado=True),
        _cofre(tenant, 3, status="revogado"),
    ])
    await test_db.commit()

    r1 = await avisar_certificados_vencendo_scheduled(now=AGORA)
    assert r1["sent"] == 1 and r1["certificados"] == 2
    assert {e["to"] for e in enviados} == {"dono@premium.com", "admin@premium.com"}
    html = enviados[0]["html"]
    assert enviados[0]["subject"] == "2 certificados digitais vencem em até 30 dias"
    assert "e-CNPJ A3 da padaria" in html and "Padaria Exemplo" in html
    assert "ESCRITORIO EXEMPLO LTDA" in html and "10 dias" in html and "25 dias" in html
    for fora in ("longe", "vencido", "bloqueado"):
        assert f">{fora}" not in html and f"{fora} ·" not in html
    assert "/certificados?aba=vencimentos" in html

    # Tick repetido no mesmo dia: nada sai de novo.
    enviados.clear()
    r2 = await avisar_certificados_vencendo_scheduled(now=AGORA + timedelta(minutes=30))
    assert r2["sent"] == 0 and r2["duplicate"] == 2 and enviados == []

    # Dia seguinte: nada mudou de marco.
    r3 = await avisar_certificados_vencendo_scheduled(now=AGORA + timedelta(days=1))
    assert r3["sent"] == 0 and enviados == []

    # 10 dias depois o de 25 cai para 15: só ele é avisado de novo.
    r4 = await avisar_certificados_vencendo_scheduled(now=AGORA + timedelta(days=10))
    assert r4["sent"] == 1 and r4["certificados"] == 1
    assert enviados[0]["subject"] == "Certificado digital vence em até 15 dias"
    assert "e-CNPJ A3 da padaria" in enviados[0]["html"]
    assert "ESCRITORIO EXEMPLO LTDA" not in enviados[0]["html"]


@pytest.mark.asyncio
async def test_renovado_volta_a_ser_avisado(test_db, premium_setup, enviados):  # noqa: F811
    plan, tenant, dono = premium_setup
    cliente = _cliente(tenant)
    test_db.add(cliente)
    await test_db.flush()
    cert = _registro(tenant, cliente, 20)
    test_db.add(cert)
    await test_db.commit()

    assert (await avisar_certificados_vencendo_scheduled(now=AGORA))["sent"] == 1

    # Renovou com validade nova, que também cai em 30 dias: aviso novo.
    cert.valid_until = HOJE + timedelta(days=28)
    await test_db.commit()
    assert (await avisar_certificados_vencendo_scheduled(now=AGORA))["sent"] == 1
    assert len(enviados) == 2


@pytest.mark.asyncio
async def test_sem_envio_tenta_de_novo(test_db, premium_setup, monkeypatch):  # noqa: F811
    plan, tenant, dono = premium_setup
    cliente = _cliente(tenant)
    test_db.add(cliente)
    await test_db.flush()
    test_db.add(_registro(tenant, cliente, 12))
    await test_db.commit()

    async def falha(to, subject, html, idempotency_key=None):
        return False

    monkeypatch.setattr(email_service, "send_email", falha)
    r1 = await avisar_certificados_vencendo_scheduled(now=AGORA)
    assert r1["failed"] == 1 and r1["sent"] == 0

    chamadas = []

    async def ok(to, subject, html, idempotency_key=None):
        chamadas.append(to)
        return True

    monkeypatch.setattr(email_service, "send_email", ok)
    r2 = await avisar_certificados_vencendo_scheduled(now=AGORA + timedelta(hours=1))
    assert r2["sent"] == 1 and chamadas == ["dono@premium.com"]


@pytest.mark.asyncio
async def test_conta_so_leitura_nao_recebe(test_db, premium_setup, enviados):  # noqa: F811
    plan, tenant, dono = premium_setup
    cliente = _cliente(tenant)
    test_db.add(cliente)
    await test_db.flush()
    test_db.add_all([
        _registro(tenant, cliente, 12),
        TenantSubscription(
            tenant_id=tenant.id, plan_id=plan.id, status="trialing",
            trial_ends_at=AGORA - timedelta(days=3), billing_cycle="mensal",
            amount=plan.price_monthly, billing_provider="mercadopago",
        ),
    ])
    await test_db.commit()

    r = await avisar_certificados_vencendo_scheduled(now=AGORA)
    assert r["sent"] == 0 and r["skipped_expired"] == 1 and enviados == []


def test_assunto_e_escape():
    from app.services.aviso_certificados import CertificadoVencendo

    um = CertificadoVencendo(
        origem="venc", id=uuid.uuid4(), descricao="<b>x</b>", cliente="A & B",
        tipo="A1", validade=HOJE, dias=0,
    )
    assunto, html = render_aviso_certificados_email([um], "https://exemplo.test/certificados")
    assert assunto == "Certificado digital vence em até 15 dias"
    assert "&lt;b&gt;x&lt;/b&gt;" in html and "A &amp; B" in html and "vence hoje" in html
