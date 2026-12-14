"""SEC-M6: registrar dispositivo offline exige login recente ou senha; o logout
revoga o dispositivo no servidor; entrar um dispositivo novo avisa o usuário
por e-mail. O token de acesso renovado pelo token de dispositivo nunca conta
como login recente (senão um token roubado virava 180 dias de acesso).
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from jose import jwt as jose_jwt
from sqlalchemy import select

from app.core.config import settings
from app.core.security import create_access_token, create_device_token
from app.models.sync import SyncDevice

pytestmark = pytest.mark.integration


def _body(device_id=None, **extra):
    return {"id": str(device_id or uuid.uuid4()), "name": "Chrome no Windows", "platform": "web", **extra}


def _headers(user, auth_time=None):
    token = create_access_token(str(user.id), str(user.tenant_id), user.role.value, auth_time=auth_time)
    return {"Authorization": f"Bearer {token}", "X-Tenant-ID": str(user.tenant_id)}


def _token_sem_auth_time(user):
    """Token no formato antigo (sem o claim auth_time)."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id), "tenant_id": str(user.tenant_id), "role": user.role.value,
        "exp": now + timedelta(minutes=30), "iat": now,
    }
    token = jose_jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    return {"Authorization": f"Bearer {token}", "X-Tenant-ID": str(user.tenant_id)}


@pytest.fixture
def emails(monkeypatch):
    enviados: list[dict] = []

    async def fake_send(to, subject, html, idempotency_key=None):
        enviados.append({"to": to, "subject": subject, "html": html})
        return True

    from app.api.v1.endpoints import sync as sync_module
    monkeypatch.setattr(sync_module, "send_email", fake_send)
    return enviados


async def test_login_recente_registra_e_avisa_por_email(client_with_auth_a, emails):
    http, user, _c, _db = client_with_auth_a
    resp = http.post("/api/v1/sync/devices", json=_body(), headers=_headers(user))
    assert resp.status_code == 201, resp.text
    assert len(emails) == 1
    assert emails[0]["to"] == user.email
    assert "Chrome no Windows" in emails[0]["html"]


async def test_reregistro_do_mesmo_dispositivo_nao_manda_outro_email(client_with_auth_a, emails):
    http, user, _c, _db = client_with_auth_a
    device_id = uuid.uuid4()
    assert http.post("/api/v1/sync/devices", json=_body(device_id), headers=_headers(user)).status_code == 201
    assert http.post("/api/v1/sync/devices", json=_body(device_id), headers=_headers(user)).status_code == 201
    assert len(emails) == 1


async def test_login_antigo_sem_senha_e_recusado(client_with_auth_a, emails):
    http, user, _c, _db = client_with_auth_a
    antigo = datetime.now(timezone.utc) - timedelta(minutes=6)
    resp = http.post("/api/v1/sync/devices", json=_body(), headers=_headers(user, auth_time=antigo))
    assert resp.status_code == 403
    assert resp.headers.get("x-error-code") == "RECENT_LOGIN_REQUIRED"
    assert emails == []


async def test_token_sem_auth_time_e_recusado(client_with_auth_a, emails):
    http, user, _c, _db = client_with_auth_a
    resp = http.post("/api/v1/sync/devices", json=_body(), headers=_token_sem_auth_time(user))
    assert resp.status_code == 403


async def test_login_antigo_com_senha_certa_registra(client_with_auth_a, emails):
    http, user, _c, _db = client_with_auth_a
    antigo = datetime.now(timezone.utc) - timedelta(hours=2)
    resp = http.post(
        "/api/v1/sync/devices", json=_body(password="password123"), headers=_headers(user, auth_time=antigo)
    )
    assert resp.status_code == 201, resp.text


async def test_login_antigo_com_senha_errada_e_recusado(client_with_auth_a, emails):
    http, user, _c, _db = client_with_auth_a
    antigo = datetime.now(timezone.utc) - timedelta(hours=2)
    resp = http.post(
        "/api/v1/sync/devices", json=_body(password="errada-123"), headers=_headers(user, auth_time=antigo)
    )
    assert resp.status_code == 403
    assert resp.headers.get("x-error-code") == "RECENT_LOGIN_REQUIRED"


async def test_token_renovado_pelo_dispositivo_nao_registra_outro(client_with_auth_a, emails):
    """Token de dispositivo roubado não serve para registrar um dispositivo novo."""
    http, user, _c, _db = client_with_auth_a
    assert http.post("/api/v1/sync/devices", json=_body(), headers=_headers(user)).status_code == 201
    device = (await _db.execute(select(SyncDevice).where(SyncDevice.user_id == user.id))).scalars().first()
    # cadeia que começou há 10 dias
    inicio = datetime.now(timezone.utc) - timedelta(days=10)
    dev_token = create_device_token(
        str(user.id), str(user.tenant_id), user.role.value, str(device.id), first_issued_at=inicio
    )
    renov = http.post(
        "/api/v1/sync/devices/token",
        headers={"Authorization": f"Bearer {dev_token}", "X-Tenant-ID": str(user.tenant_id)},
    )
    assert renov.status_code == 200, renov.text
    access = renov.json()["access_token"]
    claims = jose_jwt.get_unverified_claims(access)
    assert claims["auth_time"] <= int(inicio.timestamp()) + 1

    resp = http.post(
        "/api/v1/sync/devices", json=_body(),
        headers={"Authorization": f"Bearer {access}", "X-Tenant-ID": str(user.tenant_id)},
    )
    assert resp.status_code == 403


async def test_logout_com_token_de_dispositivo_revoga_no_servidor(client_with_auth_a, test_db, emails):
    http, user, _c, _db = client_with_auth_a
    resp = http.post("/api/v1/sync/devices", json=_body(), headers=_headers(user))
    device_id = resp.json()["device"]["id"]
    dev_token = resp.json()["device_token"]

    out = http.post("/api/v1/auth/logout", json={"device_token": dev_token})
    assert out.status_code == 200

    device = await test_db.get(SyncDevice, uuid.UUID(device_id))
    await test_db.refresh(device)
    assert device.revoked_at is not None

    # o token do dispositivo deixa de valer
    renov = http.post(
        "/api/v1/sync/devices/token",
        headers={"Authorization": f"Bearer {dev_token}", "X-Tenant-ID": str(user.tenant_id)},
    )
    assert renov.status_code == 401


async def test_logout_sem_corpo_ou_com_token_invalido_continua_200(client_with_auth_a):
    http, _user, _c, _db = client_with_auth_a
    assert http.post("/api/v1/auth/logout").status_code == 200
    assert http.post("/api/v1/auth/logout", json={"device_token": "lixo"}).status_code == 200
    # token comum (não de dispositivo) não revoga nada
    assert http.post("/api/v1/auth/logout", json={"device_token": create_access_token(
        str(uuid.uuid4()), str(uuid.uuid4()), "owner")}).status_code == 200
