"""Usuário CLIENT (portal) não pode usar rotas de equipe do escritório.

Antes: o JWT do portal valia em /operations/clients, /reports etc. e o cliente
via os dados de todos os outros clientes do mesmo escritório (TEN-1).
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.core.security import create_access_token, get_password_hash
from app.models.user import User, UserRole


@pytest.fixture
async def portal_client_http(test_db, tenant_a, client_a):
    from app.core.deps import get_db
    from app.main import app

    user = User(
        id=uuid.uuid4(),
        email="cliente.portal@example.com",
        hashed_password=get_password_hash("password123"),
        full_name="Cliente Portal",
        tenant_id=tenant_a.id,
        role=UserRole.CLIENT,
        is_active=True,
    )
    test_db.add(user)
    client_a.portal_user_id = user.id
    await test_db.commit()

    app.dependency_overrides[get_db] = lambda: test_db
    http = TestClient(app)
    token = create_access_token(
        user_id=str(user.id), tenant_id=str(tenant_a.id), role=UserRole.CLIENT.value
    )
    http.headers.update(
        {"Authorization": f"Bearer {token}", "X-Tenant-ID": str(tenant_a.id)}
    )
    yield http
    app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/clients",
        "/api/v1/receivables",
        "/api/v1/reports/summary",
        "/api/v1/guias",
        "/api/v1/invoices",
    ],
)
async def test_client_role_blocked_from_staff_routes(portal_client_http, path):
    resp = portal_client_http.get(path)
    assert resp.status_code == 403, f"{path} -> {resp.status_code}"


async def test_client_role_keeps_portal_and_own_account(portal_client_http):
    assert portal_client_http.get("/api/v1/portal/my-data").status_code != 403
    assert portal_client_http.get("/api/v1/auth/me").status_code == 200


# SEC-A2: o cliente do portal só alcança as rotas de conta da lista exata.
@pytest.mark.parametrize(
    "method,path",
    [
        ("get", "/api/v1/auth/tenant"),
        ("patch", "/api/v1/auth/tenant"),
        ("post", "/api/v1/auth/me/welcome-tour"),
        ("post", "/api/v1/auth/verify-email/resend"),
    ],
)
async def test_client_role_blocked_from_office_account_routes(portal_client_http, method, path):
    kwargs = {"json": {"name": "Escritório tomado"}} if method == "patch" else {}
    resp = getattr(portal_client_http, method)(path, **kwargs)
    assert resp.status_code == 403, f"{method} {path} -> {resp.status_code}"


async def test_client_role_keeps_own_account_routes(portal_client_http):
    assert portal_client_http.get("/api/v1/auth/2fa/status").status_code == 200
    assert portal_client_http.post("/api/v1/auth/logout").status_code == 200
    resp = portal_client_http.post(
        "/api/v1/auth/change-password",
        json={"current_password": "errada-123", "new_password": "OutraSenha123"},
    )
    assert resp.status_code == 400  # chegou na rota (senha atual errada), não 403


def test_client_path_allowed_exact_list():
    from app.core.deps import _client_path_allowed

    assert _client_path_allowed("/api/v1/auth/me")
    assert _client_path_allowed("/api/v1/auth/2fa/setup")
    assert _client_path_allowed("/api/v1/auth/change-password")
    assert not _client_path_allowed("/api/v1/auth/tenant")
    assert not _client_path_allowed("/api/v1/auth/me/welcome-tour")
    assert not _client_path_allowed("/api/v1/auth/meu")
