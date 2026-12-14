"""Módulo Equipe (Lote N5, EQP-01): listar, convidar, reenviar, cancelar,
remover e aceitar convite, com limite do plano e permissões por papel."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.v1.endpoints import team as team_mod
from app.core.security import create_access_token, get_password_hash, verify_password
from app.models.plan import Plan
from app.models.team import TeamInvite
from app.models.user import User, UserRole
from app.services.catalog_cache import invalidate_plans

_RECURSOS = {"calculator": True, "ai_chat": True, "portal_cliente": True, "obrigacoes": True}


@pytest.fixture
def emails(monkeypatch):
    """Captura os e-mails do convite (nenhum sai de verdade)."""
    enviados = []

    async def _send(to, subject, html, **kw):
        enviados.append({"to": to, "subject": subject, "html": html})
        return True

    monkeypatch.setattr(team_mod, "send_email", _send)
    return enviados


def _token_do_email(html: str) -> str:
    return html.split("convite-equipe?token=", 1)[1].split('"', 1)[0]


async def _plano(test_db, tenant, max_users):
    test_db.add(Plan(
        id=uuid.uuid4(), slug="intermediario", name="Intermediario", price_monthly=Decimal("149.00"),
        features=_RECURSOS, active=True, max_clients=None, max_users=max_users,
        max_ai_calls_month=None, max_documents_per_client=None,
    ))
    tenant.plan_slug = "intermediario"
    await test_db.commit()
    invalidate_plans()


def _http_de(user: User) -> TestClient:
    from app.main import app

    http = TestClient(app)
    token = create_access_token(user_id=str(user.id), tenant_id=str(user.tenant_id), role=user.role.value)
    http.headers.update({"Authorization": f"Bearer {token}", "X-Tenant-ID": str(user.tenant_id)})
    return http


async def _membro(test_db, tenant_id, email, role=UserRole.MEMBER, ativo=True) -> User:
    u = User(
        id=uuid.uuid4(), email=email, hashed_password=get_password_hash("senha-forte-1"),
        full_name=email.split("@")[0], tenant_id=tenant_id, role=role, is_active=ativo,
    )
    test_db.add(u)
    await test_db.commit()
    return u


def _publico() -> TestClient:
    from app.main import app

    return TestClient(app)


# ─── Convidar e aceitar ───────────────────────────────────────────────────────


async def test_dono_convida_e_convidado_aceita_e_entra(client_with_auth_a, emails):
    http, user_a, _, test_db = client_with_auth_a

    r = http.post("/api/v1/equipe/convites", json={"email": "Nova.Pessoa@Exemplo.com", "role": "member"})
    assert r.status_code == 201, r.text
    corpo = r.json()
    assert corpo["email_enviado"] is True and corpo["link_convite"] is None
    assert corpo["convite"]["email"] == "nova.pessoa@exemplo.com"
    assert corpo["convite"]["papel"] == "Contador"
    assert len(emails) == 1 and emails[0]["to"] == "nova.pessoa@exemplo.com"

    token = _token_do_email(emails[0]["html"])
    # O banco guarda só o hash do token.
    convite = (await test_db.execute(select(TeamInvite))).scalar_one()
    assert convite.token_hash != token and token not in convite.token_hash

    info = _publico().post("/api/v1/equipe/convite/consultar", json={"token": token})
    assert info.status_code == 200, info.text
    assert info.json()["escritorio"] == "Accounting Firm A"

    aceite = _publico().post("/api/v1/equipe/convite/aceitar", json={
        "token": token, "full_name": "Nova Pessoa", "password": "SenhaNova123",
    })
    assert aceite.status_code == 200, aceite.text

    novo = (await test_db.execute(select(User).where(User.email == "nova.pessoa@exemplo.com"))).scalar_one()
    assert novo.tenant_id == user_a.tenant_id
    assert novo.role == UserRole.MEMBER and novo.is_active
    assert novo.email_verified_at is not None
    assert verify_password("SenhaNova123", novo.hashed_password)

    login = _publico().post("/api/v1/auth/login", data={"username": "nova.pessoa@exemplo.com", "password": "SenhaNova123"})
    assert login.status_code == 200, login.text

    # Uso único: o mesmo link não serve de novo.
    de_novo = _publico().post("/api/v1/equipe/convite/aceitar", json={
        "token": token, "full_name": "Outra", "password": "SenhaNova123",
    })
    assert de_novo.status_code == 400

    lista = http.get("/api/v1/equipe").json()
    assert {m["email"] for m in lista["membros"]} == {user_a.email, "nova.pessoa@exemplo.com"}
    assert lista["convites"] == [] and lista["usados"] == 2


async def test_sem_email_configurado_devolve_link_para_o_dono(client_with_auth_a, monkeypatch):
    http, *_ = client_with_auth_a

    async def _falha(**kw):
        return False

    monkeypatch.setattr(team_mod, "send_email", _falha)
    r = http.post("/api/v1/equipe/convites", json={"email": "sem.email@exemplo.com"})
    assert r.status_code == 201, r.text
    assert r.json()["email_enviado"] is False
    assert "/convite-equipe?token=" in r.json()["link_convite"]


async def test_email_com_conta_ativa_em_outro_escritorio_nao_pode_ser_convidado(
    client_with_auth_a, user_b, emails
):
    http, *_ = client_with_auth_a
    r = http.post("/api/v1/equipe/convites", json={"email": user_b.email})
    assert r.status_code == 409
    assert emails == []


async def test_convite_repetido_pede_reenviar(client_with_auth_a, emails):
    http, *_ = client_with_auth_a
    assert http.post("/api/v1/equipe/convites", json={"email": "x@exemplo.com"}).status_code == 201
    r = http.post("/api/v1/equipe/convites", json={"email": "X@exemplo.com"})
    assert r.status_code == 409 and "Reenviar" in r.json()["detail"]


async def test_convite_expirado_nao_aceita(client_with_auth_a, emails):
    http, _, _, test_db = client_with_auth_a
    http.post("/api/v1/equipe/convites", json={"email": "atrasado@exemplo.com"})
    token = _token_do_email(emails[0]["html"])
    convite = (await test_db.execute(select(TeamInvite))).scalar_one()
    convite.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    await test_db.commit()

    r = _publico().post("/api/v1/equipe/convite/aceitar", json={
        "token": token, "full_name": "Atrasado", "password": "SenhaNova123",
    })
    assert r.status_code == 400
    assert http.get("/api/v1/equipe").json()["convites"][0]["status"] == "expired"


async def test_token_invalido_nao_revela_nada(client):
    r = client.post("/api/v1/equipe/convite/consultar", json={"token": "x" * 43})
    assert r.status_code == 400
    assert "Convite inválido" in r.json()["detail"]


# ─── Reenviar e cancelar ──────────────────────────────────────────────────────


async def test_reenviar_troca_o_link_e_o_antigo_morre(client_with_auth_a, emails):
    http, *_ = client_with_auth_a
    convite_id = http.post("/api/v1/equipe/convites", json={"email": "re@exemplo.com"}).json()["convite"]["id"]
    antigo = _token_do_email(emails[0]["html"])

    r = http.post(f"/api/v1/equipe/convites/{convite_id}/reenviar")
    assert r.status_code == 200, r.text
    novo = _token_do_email(emails[1]["html"])
    assert novo != antigo

    assert _publico().post("/api/v1/equipe/convite/consultar", json={"token": antigo}).status_code == 400
    assert _publico().post("/api/v1/equipe/convite/consultar", json={"token": novo}).status_code == 200


async def test_cancelar_convite_invalida_o_link(client_with_auth_a, emails):
    http, *_ = client_with_auth_a
    convite_id = http.post("/api/v1/equipe/convites", json={"email": "cancela@exemplo.com"}).json()["convite"]["id"]
    token = _token_do_email(emails[0]["html"])

    assert http.delete(f"/api/v1/equipe/convites/{convite_id}").status_code == 204
    assert _publico().post("/api/v1/equipe/convite/consultar", json={"token": token}).status_code == 400
    assert http.get("/api/v1/equipe").json()["convites"] == []


# ─── Limite do plano ──────────────────────────────────────────────────────────


async def test_limite_do_plano_conta_equipe_e_convites_pendentes(client_with_auth_a, tenant_a, emails):
    http, _, _, test_db = client_with_auth_a
    await _plano(test_db, tenant_a, max_users=2)  # dono + 1

    assert http.post("/api/v1/equipe/convites", json={"email": "um@exemplo.com"}).status_code == 201
    r = http.post("/api/v1/equipe/convites", json={"email": "dois@exemplo.com"})
    assert r.status_code == 403
    assert r.headers["x-error-code"] == "LIMITE_USUARIOS"

    lista = http.get("/api/v1/equipe").json()
    assert lista["limite"] == 2 and lista["usados"] == 1 and lista["convites_pendentes"] == 1


async def test_aceite_confere_o_limite_de_novo(client_with_auth_a, tenant_a, emails):
    http, _, _, test_db = client_with_auth_a
    http.post("/api/v1/equipe/convites", json={"email": "tarde@exemplo.com"})
    token = _token_do_email(emails[0]["html"])
    # O plano caiu para 1 usuário depois do convite.
    await _plano(test_db, tenant_a, max_users=1)

    r = _publico().post("/api/v1/equipe/convite/aceitar", json={
        "token": token, "full_name": "Tarde", "password": "SenhaNova123",
    })
    assert r.status_code == 403
    assert (await test_db.execute(select(User).where(User.email == "tarde@exemplo.com"))).scalar_one_or_none() is None


# ─── Permissões e remoção ─────────────────────────────────────────────────────


async def test_contador_ve_a_equipe_mas_nao_gerencia(client_with_auth_a, emails):
    _, user_a, _, test_db = client_with_auth_a
    contador = await _membro(test_db, user_a.tenant_id, "contador@firma-a.com")
    http_c = _http_de(contador)

    lista = http_c.get("/api/v1/equipe")
    assert lista.status_code == 200
    assert lista.json()["pode_gerenciar"] is False
    assert http_c.post("/api/v1/equipe/convites", json={"email": "z@exemplo.com"}).status_code == 403
    assert http_c.delete(f"/api/v1/equipe/membros/{user_a.id}").status_code == 403


async def test_admin_convida_contador_mas_nao_admin(client_with_auth_a, emails):
    _, user_a, _, test_db = client_with_auth_a
    admin = await _membro(test_db, user_a.tenant_id, "admin@firma-a.com", role=UserRole.ADMIN)
    http_adm = _http_de(admin)

    assert http_adm.post("/api/v1/equipe/convites", json={"email": "c@exemplo.com", "role": "member"}).status_code == 201
    assert http_adm.post("/api/v1/equipe/convites", json={"email": "a@exemplo.com", "role": "admin"}).status_code == 403


async def test_remover_desativa_derruba_sessao_e_nao_apaga(client_with_auth_a, emails):
    http, user_a, _, test_db = client_with_auth_a
    contador = await _membro(test_db, user_a.tenant_id, "sai@firma-a.com")
    http_c = _http_de(contador)
    assert http_c.get("/api/v1/auth/me").status_code == 200

    assert http.delete(f"/api/v1/equipe/membros/{contador.id}").status_code == 204
    await test_db.refresh(contador)
    assert contador.is_active is False and contador.tokens_valid_after is not None
    assert http_c.get("/api/v1/auth/me").status_code in (401, 403)

    # Pode voltar por um convite novo, com a mesma conta.
    assert http.post("/api/v1/equipe/convites", json={"email": "sai@firma-a.com"}).status_code == 201
    token = _token_do_email(emails[-1]["html"])
    r = _publico().post("/api/v1/equipe/convite/aceitar", json={
        "token": token, "full_name": "Voltou", "password": "SenhaNova123",
    })
    assert r.status_code == 200, r.text
    await test_db.refresh(contador)
    assert contador.is_active is True and contador.full_name == "Voltou"


async def test_dono_nao_e_removido_nem_a_si_mesmo(client_with_auth_a):
    http, user_a, _, test_db = client_with_auth_a
    admin = await _membro(test_db, user_a.tenant_id, "adm2@firma-a.com", role=UserRole.ADMIN)
    assert http.delete(f"/api/v1/equipe/membros/{user_a.id}").status_code == 400
    assert _http_de(admin).delete(f"/api/v1/equipe/membros/{user_a.id}").status_code == 403
    outro_admin = await _membro(test_db, user_a.tenant_id, "adm3@firma-a.com", role=UserRole.ADMIN)
    assert _http_de(admin).delete(f"/api/v1/equipe/membros/{outro_admin.id}").status_code == 403


async def test_cliente_do_portal_nao_aparece_nem_e_removido_por_aqui(client_with_auth_a):
    http, user_a, _, test_db = client_with_auth_a
    portal = await _membro(test_db, user_a.tenant_id, "cli@portal.com", role=UserRole.CLIENT)
    assert all(m["email"] != "cli@portal.com" for m in http.get("/api/v1/equipe").json()["membros"])
    assert http.delete(f"/api/v1/equipe/membros/{portal.id}").status_code == 404
