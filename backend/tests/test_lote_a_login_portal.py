"""Lote A: login, cadastro e portal (SEC-A2..A4, SEC-M2, M5, M7, SEC-B1..B4, CAD-01).

Cada teste reproduz um problema do relatório de auditoria e falhava antes da
correção. Dados fictícios (example.com, CNPJs gerados).
"""

import time
import uuid
from unittest.mock import AsyncMock

import pyotp
import pytest
from sqlalchemy import select, text

from app.api.v1.endpoints import auth as auth_ep
from app.core.config import settings
from app.core.security import create_access_token, create_mfa_token, get_password_hash
from app.core.validators import validate_cpf_or_cnpj
from app.models.operations import ClientPortalInvite, InviteStatus
from app.models.portal import PortalMagicToken
from app.models.user import User, UserRole
from app.services import email_service
from tests.test_teste_por_documento import gerar_cnpj

LOGIN = "/api/v1/auth/login"
REGISTER = "/api/v1/onboarding/register"


def _login(http, email, senha, ip=None):
    headers = {"X-Forwarded-For": ip} if ip else None
    return http.post(LOGIN, data={"username": email, "password": senha}, headers=headers)


def _bearer(user):
    token = create_access_token(str(user.id), str(user.tenant_id), user.role.value)
    return {"Authorization": f"Bearer {token}", "X-Tenant-ID": str(user.tenant_id)}


async def _novo_usuario(db, tenant_id, email, role=UserRole.MEMBER, senha="password123"):
    u = User(
        id=uuid.uuid4(), email=email, hashed_password=get_password_hash(senha),
        full_name="Pessoa Teste", tenant_id=tenant_id, role=role, is_active=True,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest.fixture
def email_on(monkeypatch):
    sender = AsyncMock(return_value=True)
    monkeypatch.setattr(email_service, "is_configured", lambda: True)
    monkeypatch.setattr(email_service, "send_email", sender)
    monkeypatch.setattr(auth_ep, "send_email", sender)
    monkeypatch.setattr(auth_ep, "email_delivery_available", lambda: True)
    return sender


# ─── SEC-A2: dados do escritório ────────────────────────────────────────────


async def test_membro_nao_altera_dados_do_escritorio(client, user_a, test_db):
    membro = await _novo_usuario(test_db, user_a.tenant_id, "membro@firma-a.com")
    r = client.patch("/api/v1/auth/tenant", json={"name": "Tomado"}, headers=_bearer(membro))
    assert r.status_code == 403
    r = client.patch("/api/v1/auth/tenant", json={"name": "Novo Nome"}, headers=_bearer(user_a))
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Novo Nome"


async def test_documento_do_escritorio_e_imutavel_e_validado(client, user_a, user_b, test_db):
    tenant_a, tenant_b = user_a.tenant, user_b.tenant
    tenant_b.document = gerar_cnpj(2001)
    await test_db.commit()
    h = _bearer(user_a)

    # Sem documento (conta antiga): inválido recusa; documento de outro escritório recusa.
    r = client.patch("/api/v1/auth/tenant", json={"document": "123"}, headers=h)
    assert r.status_code == 400 and r.headers.get("X-Error-Code") == "INVALID_DOCUMENT"
    r = client.patch("/api/v1/auth/tenant", json={"document": tenant_b.document}, headers=h)
    assert r.status_code == 400 and r.headers.get("X-Error-Code") == "DOCUMENT_ALREADY_USED"

    # Primeiro documento válido é gravado só com dígitos.
    doc = gerar_cnpj(2002)
    mascarado = f"{doc[:2]}.{doc[2:5]}.{doc[5:8]}/{doc[8:12]}-{doc[12:]}"
    r = client.patch("/api/v1/auth/tenant", json={"document": mascarado}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["document"] == doc

    # O mesmo documento (com ou sem máscara) e vazio não mudam nada; outro é recusado.
    assert client.patch("/api/v1/auth/tenant", json={"document": mascarado}, headers=h).status_code == 200
    assert client.patch("/api/v1/auth/tenant", json={"document": ""}, headers=h).status_code == 200
    r = client.patch("/api/v1/auth/tenant", json={"document": gerar_cnpj(2003)}, headers=h)
    assert r.status_code == 400 and r.headers.get("X-Error-Code") == "DOCUMENT_IMMUTABLE"
    await test_db.refresh(tenant_a)
    assert tenant_a.document == doc


# ─── SEC-M2: só dígitos ASCII ───────────────────────────────────────────────


def test_documento_com_digitos_unicode_e_invalido():
    doc = gerar_cnpj(2010)
    assert validate_cpf_or_cnpj(doc)
    # Dígitos arábicos/fullwidth passavam no \d e burlavam o "um teste por CNPJ".
    arabe = doc.translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))
    largo = doc.translate(str.maketrans("0123456789", "０１２３４５６７８９"))
    assert not validate_cpf_or_cnpj(arabe)
    assert not validate_cpf_or_cnpj(largo)


async def test_cadastro_recusa_documento_com_digitos_unicode(client, test_db):
    doc = gerar_cnpj(2011).translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))
    r = client.post(REGISTER, json={
        "company_name": "Escritório Unicode", "document": doc,
        "owner_email": "unicode@example.com", "owner_password": "SenhaForte123", "terms_accepted": True,
    })
    assert r.status_code == 400
    assert r.headers.get("X-Error-Code") == "INVALID_DOCUMENT"


# ─── SEC-A3: e-mail único entre escritórios ─────────────────────────────────


async def test_portal_recusa_email_de_conta_de_outro_escritorio(client_with_auth_a, user_b, monkeypatch):
    http, _, client_a, db = client_with_auth_a
    monkeypatch.setattr(email_service, "is_configured", lambda: False)
    client_a.email = user_b.email.upper()
    await db.commit()
    r = http.post("/api/v1/portal/magic-link/request", json={"client_id": str(client_a.id)})
    assert r.status_code == 409, r.text
    # A conta do outro escritório continua entrando normalmente.
    http.headers.pop("Authorization")
    assert _login(http, user_b.email, "password123").status_code == 200


async def test_portal_grava_email_em_minusculas(client_with_auth_a, monkeypatch):
    http, _, client_a, db = client_with_auth_a
    monkeypatch.setattr(email_service, "is_configured", lambda: False)
    client_a.email = "Cliente.Maiusculo@Example.COM"
    await db.commit()
    r = http.post("/api/v1/portal/magic-link/request", json={"client_id": str(client_a.id)})
    assert r.status_code == 200, r.text
    await db.refresh(client_a)
    user = (await db.execute(select(User).where(User.id == client_a.portal_user_id))).scalar_one()
    assert user.email == "cliente.maiusculo@example.com"


async def test_convite_recusa_email_de_conta_de_outro_escritorio(client_with_auth_a, user_b):
    http, _, client_a, _ = client_with_auth_a
    r = http.post("/api/v1/portal/invites", json={"client_id": str(client_a.id), "email": user_b.email})
    assert r.status_code == 201, r.text
    invite_id = r.json()["invite_id"]
    http.headers.pop("Authorization")
    r = http.post(f"/api/v1/portal/invites/{invite_id}/accept", json={
        "invite_id": invite_id, "password": "senha-forte-123", "full_name": "Intruso",
    })
    assert r.status_code == 409, r.text


async def test_google_com_email_duplicado_entre_escritorios_nao_da_500(client, user_a, tenant_b, test_db, monkeypatch):
    await _novo_usuario(test_db, tenant_b.id, user_a.email.upper())
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "cid")
    monkeypatch.setattr(auth_ep.google_id_token, "verify_oauth2_token",
                        lambda *a, **k: {"email": user_a.email, "name": "x", "email_verified": True})
    r = client.post("/api/v1/auth/google", json={"credential": "fake"})
    assert r.status_code == 409, r.text


# ─── SEC-A4: limite de login por IP e por e-mail ────────────────────────────


async def test_login_certo_nao_zera_o_contador_do_ip(client, user_a, user_b):
    for _ in range(9):
        assert _login(client, user_b.email, "errada-123").status_code == 401
    assert _login(client, user_a.email, "password123").status_code == 200
    assert _login(client, user_b.email, "errada-123").status_code == 401
    assert _login(client, user_b.email, "errada-123").status_code == 429


async def test_limite_por_email_alvo_vale_entre_ips(client, user_a):
    for i in range(10):
        assert _login(client, user_a.email, "errada-123", ip=f"10.0.0.{i}").status_code == 401
    # Senha certa, IP novo: o e-mail-alvo está bloqueado.
    assert _login(client, user_a.email, "password123", ip="10.9.9.9").status_code == 429
    # Outro e-mail, mesmo IP novo: segue normal.
    assert _login(client, "outra@example.com", "x" * 8, ip="10.9.9.9").status_code == 401


async def test_limite_por_email_conta_email_inexistente(client):
    for i in range(10):
        assert _login(client, "ninguem@example.com", "errada-123", ip=f"10.1.0.{i}").status_code == 401
    assert _login(client, "ninguem@example.com", "errada-123", ip="10.1.9.9").status_code == 429


# ─── SEC-B1: tempo igual com e sem conta ────────────────────────────────────


async def test_login_com_email_inexistente_roda_bcrypt(client, monkeypatch):
    chamadas = []
    original = auth_ep.verify_password
    monkeypatch.setattr(auth_ep, "verify_password", lambda p, h: chamadas.append(h) or original(p, h))
    assert _login(client, "nao.existe@example.com", "qualquer-123").status_code == 401
    assert len(chamadas) == 1


async def test_cadastro_com_email_existente_calcula_hash_e_responde_em_portugues(client, user_a, monkeypatch):
    from app.api.v1.endpoints import onboarding
    chamadas = []
    original = onboarding.get_password_hash
    monkeypatch.setattr(onboarding, "get_password_hash", lambda p: chamadas.append(1) or original(p))
    r = client.post(REGISTER, json={
        "company_name": "Outro Escritório", "document": gerar_cnpj(2020),
        "owner_email": user_a.email.upper(), "owner_password": "SenhaForte123", "terms_accepted": True,
    })
    assert r.status_code == 400
    assert r.headers.get("X-Error-Code") == "EMAIL_ALREADY_EXISTS"
    assert r.json()["detail"] == "Este e-mail já tem conta. Entre ou recupere a senha."
    assert user_a.email not in r.json()["detail"]
    assert chamadas, "o hash da senha precisa rodar também quando o e-mail existe"


# ─── CAD-01: senha longa e mensagens em português ───────────────────────────


async def test_cadastro_com_senha_acima_de_72_bytes_responde_422_em_portugues(client):
    r = client.post(REGISTER, json={
        "company_name": "Escritório Senha Longa", "document": gerar_cnpj(2030),
        "owner_email": "longa@example.com", "owner_password": "ç" * 40, "terms_accepted": True,
    })
    assert r.status_code == 422, r.text
    assert "72" in str(r.json()["detail"])


async def test_cadastro_grava_email_em_minusculas(client, test_db):
    r = client.post(REGISTER, json={
        "company_name": "Escritório Caixa Alta", "document": gerar_cnpj(2031),
        "owner_email": "Dono.Caixa@Example.COM", "owner_password": "SenhaForte123", "terms_accepted": True,
    })
    assert r.status_code == 200, r.text
    assert r.json()["user"]["email"] == "dono.caixa@example.com"
    assert _login(client, "DONO.caixa@example.com", "SenhaForte123").status_code == 200


# ─── SEC-M5: confirmação de e-mail e Google ─────────────────────────────────


async def test_cadastro_por_senha_fica_sem_email_confirmado_e_confirma_pelo_link(client, test_db, email_on):
    r = client.post(REGISTER, json={
        "company_name": "Escritório Confirma", "document": gerar_cnpj(2040),
        "owner_email": "confirma@example.com", "owner_password": "SenhaForte123", "terms_accepted": True,
    })
    assert r.status_code == 200, r.text
    user = (await test_db.execute(select(User).where(User.email == "confirma@example.com"))).scalar_one()
    assert user.email_verified_at is None

    token = auth_ep.create_email_verification_token(str(user.id), user.email)
    r = client.post("/api/v1/auth/verify-email", json={"token": token})
    assert r.status_code == 200, r.text
    await test_db.refresh(user)
    assert user.email_verified_at is not None
    # Token de outro propósito não confirma.
    assert client.post("/api/v1/auth/verify-email", json={"token": create_mfa_token(str(user.id))}).status_code == 400


async def test_reenviar_confirmacao_manda_email(client, user_a, test_db, email_on):
    user_a.email_verified_at = None
    await test_db.commit()
    r = client.post("/api/v1/auth/verify-email/resend", headers=_bearer(user_a))
    assert r.status_code == 200, r.text
    assert email_on.await_count == 1
    assert "/confirmar-email?token=" in email_on.await_args.kwargs["html"]


def _google(monkeypatch, email):
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "cid")
    monkeypatch.setattr(auth_ep.google_id_token, "verify_oauth2_token",
                        lambda *a, **k: {"email": email, "name": "x", "email_verified": True})


async def test_google_em_conta_nao_confirmada_invalida_a_senha_antiga(client, user_a, test_db, monkeypatch):
    user_a.email_verified_at = None
    await test_db.commit()
    _google(monkeypatch, user_a.email)
    r = client.post("/api/v1/auth/google", json={"credential": "fake"})
    assert r.status_code == 200, r.text
    assert "access_token" in r.json()
    await test_db.refresh(user_a)
    assert user_a.email_verified_at is not None
    assert user_a.tokens_valid_after is not None
    # Quem criou a conta com o e-mail alheio perde a senha.
    assert _login(client, user_a.email, "password123").status_code == 401


async def test_google_em_conta_confirmada_mantem_a_senha(client, user_a, test_db, monkeypatch):
    from datetime import datetime, timezone
    user_a.email_verified_at = datetime.now(timezone.utc)
    await test_db.commit()
    _google(monkeypatch, user_a.email)
    assert client.post("/api/v1/auth/google", json={"credential": "fake"}).status_code == 200
    assert _login(client, user_a.email, "password123").status_code == 200


async def test_cadastro_google_ja_nasce_confirmado(client, test_db):
    from app.core.security import create_google_signup_token
    r = client.post("/api/v1/onboarding/register-google", json={
        "signup_token": create_google_signup_token("gnovo@example.com", "G Novo"),
        "company_name": "Escritório Google", "document": gerar_cnpj(2041), "terms_accepted": True,
    })
    assert r.status_code == 200, r.text
    user = (await test_db.execute(select(User).where(User.email == "gnovo@example.com"))).scalar_one()
    assert user.email_verified_at is not None


# ─── SEC-M7: 2FA para desligar e antes da troca de senha ────────────────────


async def _ativar_totp(db, user):
    segredo = pyotp.random_base32()
    user.two_factor_enabled, user.two_factor_method, user.two_factor_secret = True, "totp", segredo
    await db.commit()
    return segredo


async def test_desligar_totp_exige_codigo(client, user_a, test_db):
    segredo = await _ativar_totp(test_db, user_a)
    h = _bearer(user_a)
    r = client.post("/api/v1/auth/2fa/disable", json={"current_password": "password123"}, headers=h)
    assert r.status_code == 400
    await test_db.refresh(user_a)
    assert user_a.two_factor_enabled is True
    r = client.post("/api/v1/auth/2fa/disable", json={
        "current_password": "password123", "otp_code": pyotp.TOTP(segredo).now(),
    }, headers=h)
    assert r.status_code == 200, r.text


async def test_desligar_2fa_por_email_exige_codigo_enviado(client, user_a, test_db, email_on):
    user_a.two_factor_enabled, user_a.two_factor_method = True, "email"
    await test_db.commit()
    h = _bearer(user_a)
    r = client.post("/api/v1/auth/2fa/disable", json={"current_password": "password123"}, headers=h)
    assert r.status_code == 400
    assert r.headers.get("X-Error-Code") == "TWO_FACTOR_CODE_REQUIRED"
    assert email_on.await_count == 1
    codigo = auth_ep._generate_email_otp(str(user_a.id))
    r = client.post("/api/v1/auth/2fa/disable", json={
        "current_password": "password123", "otp_code": codigo,
    }, headers=h)
    assert r.status_code == 200, r.text


async def test_senha_expirada_com_2fa_so_entrega_token_depois_do_codigo(client, user_a, test_db):
    segredo = await _ativar_totp(test_db, user_a)
    user_a.password_expired = True
    await test_db.commit()
    r = _login(client, user_a.email, "password123")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "requires_2fa" and "reset_token" not in body
    r = client.post("/api/v1/auth/login/verify-2fa", json={
        "mfa_token": body["mfa_token"], "otp_code": pyotp.TOTP(segredo).now(),
    })
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "password_expired"
    assert r.json()["reset_token"] and "access_token" not in r.json()


async def test_google_senha_expirada_com_2fa_pede_codigo(client, user_a, test_db, monkeypatch):
    from datetime import datetime, timezone
    await _ativar_totp(test_db, user_a)
    user_a.password_expired = True
    user_a.email_verified_at = datetime.now(timezone.utc)
    await test_db.commit()
    _google(monkeypatch, user_a.email)
    r = client.post("/api/v1/auth/google", json={"credential": "fake"})
    assert r.status_code == 200
    assert r.json()["status"] == "requires_2fa"


# ─── SEC-B2: código TOTP não vale duas vezes ────────────────────────────────


async def test_codigo_totp_nao_pode_ser_reusado(client, user_a, test_db):
    segredo = await _ativar_totp(test_db, user_a)
    codigo = pyotp.TOTP(segredo).now()

    def verificar():
        return client.post("/api/v1/auth/login/verify-2fa", json={
            "mfa_token": create_mfa_token(str(user_a.id)), "otp_code": codigo,
        })

    assert verificar().status_code == 200
    assert verificar().status_code == 401
    # O código do período seguinte (janela de tolerância) ainda entra.
    proximo = pyotp.TOTP(segredo).at(time.time() + 30)
    r = client.post("/api/v1/auth/login/verify-2fa", json={
        "mfa_token": create_mfa_token(str(user_a.id)), "otp_code": proximo,
    })
    assert r.status_code == 200, r.text


# ─── SEC-B3: reenvio do código e Google com limite ──────────────────────────


async def test_reenvio_do_codigo_no_maximo_3_em_10_min(client, user_a, test_db, email_on):
    user_a.two_factor_enabled, user_a.two_factor_method = True, "email"
    await test_db.commit()
    mfa = create_mfa_token(str(user_a.id))
    for _ in range(3):
        assert client.post("/api/v1/auth/login/resend-2fa", json={"mfa_token": mfa}).status_code == 200
    assert client.post("/api/v1/auth/login/resend-2fa", json={"mfa_token": mfa}).status_code == 429
    assert email_on.await_count == 3


async def test_google_tem_limite_por_ip(client, monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "cid")

    def invalido(*a, **k):
        raise ValueError("token ruim")

    monkeypatch.setattr(auth_ep.google_id_token, "verify_oauth2_token", invalido)
    for _ in range(10):
        assert client.post("/api/v1/auth/google", json={"credential": "x"}).status_code == 401
    assert client.post("/api/v1/auth/google", json={"credential": "x"}).status_code == 429


# ─── SEC-B4: link mágico e convite de uso único sem corrida ─────────────────


async def test_link_magico_nao_vale_duas_vezes_mesmo_com_leitura_antiga(client_with_auth_a, monkeypatch):
    """Simula a corrida: a sessão já leu o token como "não usado" quando outra
    requisição o consome. A troca precisa ser um UPDATE condicional."""
    http, _, client_a, db = client_with_auth_a
    monkeypatch.setattr(email_service, "is_configured", lambda: False)
    r = http.post("/api/v1/portal/magic-link/request", json={"client_id": str(client_a.id)})
    raw = r.json()["portal_link"].split("token=")[1]
    magic = (await db.execute(select(PortalMagicToken).where(PortalMagicToken.used == False))).scalar_one()  # noqa: E712
    assert magic.used is False
    await db.execute(text("UPDATE portal_magic_tokens SET used = 1 WHERE id = :id"), {"id": magic.id.hex})
    http.headers.pop("Authorization")
    r = http.post("/api/v1/portal/magic-link/verify", json={"token": raw})
    assert r.status_code == 401, r.text


async def test_link_magico_confirma_o_email_do_cliente(client_with_auth_a, monkeypatch):
    http, _, client_a, db = client_with_auth_a
    monkeypatch.setattr(email_service, "is_configured", lambda: False)
    r = http.post("/api/v1/portal/magic-link/request", json={"client_id": str(client_a.id)})
    raw = r.json()["portal_link"].split("token=")[1]
    http.headers.pop("Authorization")
    assert http.post("/api/v1/portal/magic-link/verify", json={"token": raw}).status_code == 200
    await db.refresh(client_a)
    user = (await db.execute(select(User).where(User.id == client_a.portal_user_id))).scalar_one()
    await db.refresh(user)
    assert user.email_verified_at is not None


async def test_convite_nao_e_aceito_duas_vezes_mesmo_com_leitura_antiga(client_with_auth_a):
    http, _, client_a, db = client_with_auth_a
    r = http.post("/api/v1/portal/invites", json={"client_id": str(client_a.id), "email": "corrida@example.com"})
    invite_id = r.json()["invite_id"]
    invite = (await db.execute(select(ClientPortalInvite))).scalar_one()
    assert invite.status == InviteStatus.PENDING
    await db.execute(
        text("UPDATE client_portal_invites SET status = 'accepted' WHERE id = :id"),
        {"id": uuid.UUID(invite_id).hex},
    )
    http.headers.pop("Authorization")
    r = http.post(f"/api/v1/portal/invites/{invite_id}/accept", json={
        "invite_id": invite_id, "password": "senha-forte-123", "full_name": "Corrida",
    })
    assert r.status_code in (400, 409), r.text
    users = (await db.execute(select(User).where(User.email == "corrida@example.com"))).scalars().all()
    assert users == []
