"""
Authentication Endpoints for FiscWise

Handles user authentication, login, token generation, and
Two-Factor Authentication (2FA) setup and verification.

2FA Flow:
  1. POST /auth/login  →  if 2FA enabled: returns {status: "requires_2fa", mfa_token: "..."}
  2. POST /auth/login/verify-2fa  →  validates OTP code + mfa_token, returns full AuthResponse
  3. GET  /auth/2fa/setup   →  generates TOTP secret + QR code URI (authenticated)
  4. POST /auth/2fa/enable  →  confirms first OTP code, activates 2FA (authenticated)
  5. POST /auth/2fa/disable →  deactivates 2FA after password confirmation (authenticated)
"""

import io
import uuid
import base64
import hashlib
import hmac
import logging
import secrets
import string
from datetime import datetime, timezone, timedelta
from functools import lru_cache

import pyotp
import qrcode

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from jose import jwt
from pydantic import BaseModel, EmailStr, Field
from typing import Optional, Union
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import campo_cifrado
from app.core.config import settings
from app.core.deps import _set_current_tenant_context, get_db, get_current_user, signup_complete
from app.core.plan_access import info_teste, resolve_tenant_plan
from app.core.security import (
    verify_password,
    create_access_token,
    create_mfa_token,
    create_google_signup_token,
    verify_mfa_token,
    get_password_hash,
    create_password_reset_token,
    decode_password_reset_token,
    password_reset_token_matches_user,
)
from app.core.auth_rate_limiter import (
    _redis as _otp_redis,
    auth_rate_limiter,
    get_client_ip,
    login_email_key,
)
from app.core.validators import somente_digitos, validate_cpf_or_cnpj
from app.core.log_seguro import mask_email
from app.models.tenant import Tenant
from app.models.user import User, UserRole
from app.schemas.token import AuthResponse, UserInfo
from app.services.audit import log_audit_event
from app.services.email_service import (
    _base_layout,
    email_delivery_available,
    render_otp_email,
    render_password_reset_email,
    send_email,
)

logger = logging.getLogger(__name__)

router = APIRouter()

# ─── OTP e-mail cache (in-process, por simplicidade) ─────────────────────────
# Em produção com múltiplas instâncias, use Redis.
_EMAIL_OTP_STORE: dict[str, tuple[str, datetime]] = {}
_EMAIL_OTP_TTL_MINUTES = 10


def _generate_email_otp(user_id: str) -> str:
    """Generate and cache a 6-digit OTP for email verification.

    Com REDIS_URL o código fica no Redis (TTL), visível para todas as
    instâncias: em memória, o login caía noutra instância e o código "sumia".
    """
    code = "".join(secrets.choice(string.digits) for _ in range(6))
    if _otp_redis is not None:
        try:
            _otp_redis.set(f"otp:email:{user_id}", code, ex=_EMAIL_OTP_TTL_MINUTES * 60)
            return code
        except Exception as exc:
            logger.warning("Redis indisponível para OTP (%s); usando memória", exc)
    _EMAIL_OTP_STORE[user_id] = (code, datetime.now(timezone.utc))
    return code


def _verify_email_otp(user_id: str, code: str) -> bool:
    """Verify cached email OTP. Returns True if valid and not expired."""
    if _otp_redis is not None:
        try:
            key = f"otp:email:{user_id}"
            stored = _otp_redis.get(key)
            if stored is not None:
                # delete()==1 só para quem consumiu primeiro: uso único mesmo
                # com duas requisições simultâneas.
                return secrets.compare_digest(stored, code) and _otp_redis.delete(key) == 1
        except Exception as exc:
            logger.warning("Redis indisponível para OTP (%s); usando memória", exc)
    entry = _EMAIL_OTP_STORE.get(user_id)
    if not entry:
        return False
    stored_code, created_at = entry
    if datetime.now(timezone.utc) - created_at > timedelta(minutes=_EMAIL_OTP_TTL_MINUTES):
        _EMAIL_OTP_STORE.pop(user_id, None)
        return False
    if secrets.compare_digest(stored_code, code):
        _EMAIL_OTP_STORE.pop(user_id, None)
        return True
    return False


_EMAIL_2FA_SEND_FAILED = (
    "Não foi possível enviar o código de verificação por e-mail agora. "
    "Tente novamente em instantes ou fale com o suporte."
)


async def _send_login_otp_or_503(user: User) -> None:
    """Gera e envia o código do 2FA por e-mail; sem envio real → 503 claro
    (antes respondia "código enviado" mesmo quando nada saía)."""
    otp_code = _generate_email_otp(str(user.id))
    sent = await send_email(
        to=user.email,
        subject="Seu código de acesso FiscWise",
        html=render_otp_email(otp_code),
    )
    logger.info("EMAIL OTP for user=%s [code redacted] sent=%s", user.id, sent)
    if not sent:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_EMAIL_2FA_SEND_FAILED,
        )


_RESEND_QUOTA_MAX = 3
_RESEND_QUOTA_MINUTES = 10
_RESEND_QUOTA_DETAIL = "Muitos códigos enviados. Aguarde {min} minuto(s) e tente de novo."


def _cota_envio_codigo(user: User) -> None:
    """SEC-B3: no máximo 3 códigos por e-mail a cada 10 min por usuário
    (reenvio no login e pedido de código para desligar o 2FA)."""
    auth_rate_limiter.hit_quota(
        f"send-otp:{user.id}", _RESEND_QUOTA_MAX, _RESEND_QUOTA_MINUTES, _RESEND_QUOTA_DETAIL
    )


@lru_cache(maxsize=1)
def _hash_ficticio() -> str:
    """Hash bcrypt fixo para o login de e-mail inexistente gastar o mesmo tempo
    que o de e-mail existente (SEC-B1: o tempo não denuncia a conta)."""
    return get_password_hash(secrets.token_urlsafe(24))


async def _totp_aceito(db: AsyncSession, user: User, secret: str, code: str) -> bool:
    """Confere o código TOTP (janela de ±1 período) e consome o período (SEC-B2).

    O mesmo código (ou um de período já usado) não entra de novo: o UPDATE
    condicional garante isso mesmo com duas requisições ao mesmo tempo.
    """
    totp = pyotp.TOTP(secret)
    agora = totp.timecode(datetime.now(timezone.utc))
    ultimo = getattr(user, "totp_last_period", None)
    for periodo in (agora - 1, agora, agora + 1):
        if ultimo is not None and periodo <= ultimo:
            continue
        if not secrets.compare_digest(totp.generate_otp(periodo), code):
            continue
        resultado = await db.execute(
            update(User)
            .where(
                User.id == user.id,
                or_(User.totp_last_period.is_(None), User.totp_last_period < periodo),
            )
            .values(totp_last_period=periodo)
            .execution_options(synchronize_session=False)
        )
        if resultado.rowcount != 1:
            return False
        user.totp_last_period = periodo
        await db.commit()
        return True
    return False


# ─── Confirmação de e-mail (SEC-M5) ───────────────────────────────────────────
#
# Token: JWT de 3 dias, propósito único, com a impressão do e-mail (HMAC): se o
# e-mail da conta mudar, o link antigo não confirma o novo. Confirmar é
# idempotente. Também confirmam o e-mail: Google com e-mail verificado e link do
# portal (provam acesso à caixa de entrada). A redefinição de senha NÃO confirma:
# o token dela também sai no login com senha expirada, sem passar pelo e-mail.

EMAIL_VERIFY_PURPOSE = "email_verify"
EMAIL_VERIFY_EXPIRE_DAYS = 3
# Liga o envio automático do e-mail de confirmação no cadastro por senha.
# Desligado até o site ter a página /confirmar-email (o link cairia num 404);
# o reenvio manual (/auth/verify-email/resend) e a confirmação já funcionam.
ENVIAR_CONFIRMACAO_NO_CADASTRO = False


def _email_fingerprint(email: str) -> str:
    return hmac.new(
        settings.JWT_SECRET_KEY.encode("utf-8"),
        (email or "").strip().lower().encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:32]


def create_email_verification_token(user_id: str, email: str) -> str:
    issued_at = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "purpose": EMAIL_VERIFY_PURPOSE,
        "em": _email_fingerprint(email),
        "exp": issued_at + timedelta(days=EMAIL_VERIFY_EXPIRE_DAYS),
        "iat": issued_at,
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def _decode_email_verification_token(token: str) -> Optional[dict]:
    try:
        payload = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    except Exception:
        return None
    if payload.get("purpose") != EMAIL_VERIFY_PURPOSE or not payload.get("sub") or not payload.get("em"):
        return None
    return payload


def _render_email_verification(link: str) -> str:
    return _base_layout(f"""\
<h1 style="margin:0 0 12px 0;font-size:18px;">Confirme o seu e-mail</h1>
<p style="margin:0 0 20px 0;font-size:14px;line-height:1.6;">
  Clique no botão abaixo para confirmar que este e-mail é seu. O link vale por
  {EMAIL_VERIFY_EXPIRE_DAYS} dias.
</p>
<div style="text-align:center;margin:0 0 20px 0;">
  <a href="{link}" style="display:inline-block;background-color:#0f766e;color:#ffffff;text-decoration:none;font-weight:600;font-size:14px;padding:12px 24px;border-radius:8px;">Confirmar e-mail</a>
</div>
<p style="margin:0;font-size:13px;line-height:1.6;">
  Se você não criou uma conta no FiscWise, ignore este e-mail.
</p>""")


async def enviar_confirmacao_email(user_id: str, email: str) -> bool:
    """Envia o link de confirmação (usado no cadastro, em background, e no reenvio)."""
    token = create_email_verification_token(user_id, email)
    link = f"{settings.APP_URL.rstrip('/')}/confirmar-email?token={token}"
    sent = await send_email(
        to=email,
        subject="Confirme o seu e-mail — FiscWise",
        html=_render_email_verification(link),
    )
    if not sent:
        logger.warning("E-mail de confirmação NÃO enviado (user=%s)", user_id)
    return sent


def _marcar_email_confirmado(user: User) -> None:
    if getattr(user, "email_verified_at", None) is None:
        user.email_verified_at = datetime.now(timezone.utc)


def _build_auth_response(user: User, tenant_id: str) -> AuthResponse:
    """Helper to build a full AuthResponse from a User object."""
    access_token = create_access_token(
        user_id=str(user.id),
        tenant_id=str(user.tenant_id),
        role=user.role.value,
    )
    return AuthResponse(
        access_token=access_token,
        token_type="bearer",
        tenant_id=tenant_id,
        user=UserInfo(
            id=str(user.id),
            email=user.email,
            full_name=getattr(user, "full_name", None),
            phone=getattr(user, "phone", None),
            role=user.role.value,
        ),
    )


# ─── Schemas ──────────────────────────────────────────────────────────────────

class MfaChallengeResponse(BaseModel):
    """Response when 2FA is required during login."""
    status: str = "requires_2fa"
    mfa_token: str
    two_factor_method: str  # 'totp' | 'email'
    message: str


class PasswordExpiredResponse(BaseModel):
    """Senha expirada: não entra; o site leva para /redefinir-senha com este token."""
    status: str = "password_expired"
    reset_token: str
    message: str = "Sua senha expirou. Crie uma senha nova para continuar."


def _password_expired_response(user: User) -> PasswordExpiredResponse:
    return PasswordExpiredResponse(
        reset_token=create_password_reset_token(str(user.id), user.hashed_password)
    )


class Verify2FARequest(BaseModel):
    mfa_token: str = Field(..., description="Short-lived token received from login step")
    otp_code: str = Field(..., min_length=6, max_length=6, description="6-digit OTP code")


class Setup2FAResponse(BaseModel):
    secret: str
    otpauth_uri: str
    qr_code_base64: str  # PNG base64 for inline display
    method: str  # 'totp'


class Enable2FARequest(BaseModel):
    otp_code: str = Field(..., min_length=6, max_length=6)
    method: str = Field(default="totp", description="'totp' or 'email'")


class Disable2FARequest(BaseModel):
    current_password: str = Field(..., description="Current password for confirmation")
    otp_code: Optional[str] = Field(None, min_length=6, max_length=6)


class GoogleAuthRequest(BaseModel):
    credential: str  # Google ID token (JWT)


class GoogleSignupRequired(BaseModel):
    """Primeiro acesso com Google: falta concluir o cadastro do escritório."""
    status: str = "requires_signup"
    signup_token: str
    email: str
    full_name: Optional[str] = None


# ─── Login ────────────────────────────────────────────────────────────────────


def _segredo_totp(user: User) -> Optional[str]:
    """Segredo TOTP em claro (o banco guarda cifrado; legado em texto puro).

    Valor cifrado que não abre (CERT_ENCRYPTION_KEY trocada) = 2FA quebrado:
    o login responde 400 "não configurado" em vez de 500.
    """
    guardado = getattr(user, "two_factor_secret", None)
    try:
        return campo_cifrado.decifrar(guardado, contexto=campo_cifrado.contexto_totp(user.id))
    except campo_cifrado.CampoIlegivel:
        logger.error("2FA TOTP ilegível para user=%s (chave do cofre trocada?)", user.id)
        return None


async def _mfa_challenge(user: User) -> "MfaChallengeResponse":
    method = getattr(user, "two_factor_method", "totp")
    if method == "email":
        await _send_login_otp_or_503(user)
    return MfaChallengeResponse(
        status="requires_2fa",
        mfa_token=create_mfa_token(user_id=str(user.id)),
        two_factor_method=method,
        message=(
            "Código enviado para seu e-mail."
            if method == "email"
            else "Abra o app autenticador e insira o código de 6 dígitos."
        ),
    )


@router.post(
    "/login",
    summary="User Login",
    response_model=Union[AuthResponse, MfaChallengeResponse, PasswordExpiredResponse],
)
async def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
) -> Union[AuthResponse, MfaChallengeResponse, PasswordExpiredResponse]:
    """
    OAuth2 compatible token login endpoint.

    Rate limited: max 10 tentativas por IP a cada 15 minutos.
    Se 2FA ativo, retorna MfaChallengeResponse em vez do JWT definitivo.
    """
    client_ip = get_client_ip(request)
    email = (form_data.username or "").strip().lower()
    email_key = login_email_key(email)

    # ── Rate limit: por IP e por e-mail-alvo (SEC-A4) ───────────────────
    # O limite por e-mail vale somado entre IPs (botnet não testa senhas de
    # uma conta à vontade) e conta também e-mail inexistente.
    auth_rate_limiter.check_login_ip(client_ip)
    auth_rate_limiter.check_login_ip(email_key)

    def _registrar_falha() -> None:
        auth_rate_limiter.record_login_failure(client_ip)
        auth_rate_limiter.record_login_failure(email_key)

    result = await db.execute(select(User).where(func.lower(User.email) == email))
    users = result.scalars().all()

    if len(users) != 1:
        # SEC-B1: bcrypt roda também aqui, para o tempo de resposta não
        # denunciar se o e-mail tem conta. Conta como falha (evita enumeração).
        verify_password(form_data.password, _hash_ficticio())
        _registrar_falha()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="E-mail ou senha incorretos",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = users[0]

    if not verify_password(form_data.password, user.hashed_password):
        _registrar_falha()
        await log_audit_event(
            db=db,
            tenant_id=user.tenant_id,
            actor_user_id=user.id,
            actor_role=user.role.value,
            action="auth.login_failed",
            entity_type="auth",
            ip_address=client_ip,
            user_agent=request.headers.get("User-Agent") if request else None,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="E-mail ou senha incorretos",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Conta inativa. Entre em contato com o suporte.",
        )

    # Senha certa: zera só o contador do e-mail-alvo. O do IP NÃO zera
    # (SEC-A4): com uma conta própria, o atacante zerava o IP a cada 9
    # tentativas e testava senhas alheias sem fim.
    auth_rate_limiter.record_login_success(email_key)

    # ── 2FA gate (antes da senha expirada: SEC-M7) ───────────────────────────
    # Com 2FA, o token de troca de senha só sai depois do código.
    if getattr(user, "two_factor_enabled", False):
        return await _mfa_challenge(user)

    # ── Senha expirada: troca obrigatória antes de qualquer acesso ────────────
    if getattr(user, "password_expired", False):
        return _password_expired_response(user)

    # ── Normal login ───────────────────────────────────────────
    await log_audit_event(
        db=db,
        tenant_id=user.tenant_id,
        actor_user_id=user.id,
        actor_role=user.role.value,
        action="auth.login_success",
        entity_type="auth",
        ip_address=client_ip,
        user_agent=request.headers.get("User-Agent") if request else None,
    )
    return _build_auth_response(user, str(user.tenant_id))


# ─── Resend 2FA email OTP ─────────────────────────────────────────────────────

class Resend2FARequest(BaseModel):
    mfa_token: str = Field(..., description="Short-lived token received from login step")


class Resend2FAResponse(BaseModel):
    sent: bool
    message: str


@router.post("/login/resend-2fa", response_model=Resend2FAResponse, summary="Resend Email OTP")
async def resend_2fa_code(
    body: Resend2FARequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Re-generate and re-send the email OTP for users whose 2FA method is 'email'.
    Only valid for the email OTP method; TOTP codes are generated by authenticator apps.
    Limite: 3 envios por usuário a cada 10 min (SEC-B3).
    """
    from app.core.security import verify_mfa_token

    user_id = verify_mfa_token(body.mfa_token)
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Token inválido ou expirado. Faça login novamente.",
        )

    result = await db.execute(select(User).where(User.id == uuid.UUID(user_id)))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Usuário não encontrado.")

    method = getattr(user, "two_factor_method", "totp")
    if method != "email":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reenvio de código não disponível para autenticação por app TOTP.",
        )

    _cota_envio_codigo(user)
    otp_code = _generate_email_otp(str(user.id))
    sent = await send_email(
        to=user.email,
        subject="Seu código de acesso FiscWise",
        html=render_otp_email(otp_code),
    )
    logger.info("RESEND EMAIL OTP for user=%s [code redacted] sent=%s", user.id, sent)

    return Resend2FAResponse(
        sent=sent,
        message=("Novo código enviado para o seu e-mail." if sent else _EMAIL_2FA_SEND_FAILED),
    )


# ─── Verify 2FA ───────────────────────────────────────────────────────────────

@router.post(
    "/login/verify-2fa",
    response_model=Union[AuthResponse, PasswordExpiredResponse],
    summary="Complete 2FA Login",
)
async def verify_2fa(
    body: Verify2FARequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Union[AuthResponse, PasswordExpiredResponse]:
    """
    Segundo passo do fluxo de login 2FA.

    Rate limited: max 5 tentativas por user_id a cada 15 minutos.
    Após 5 falhas o user_id é bloqueado por 15 minutos.
    """
    user_id = verify_mfa_token(body.mfa_token)
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de desafio 2FA inválido ou expirado. Faça login novamente.",
        )

    # ── Rate limit check (user_id) ───────────────────────────────────
    auth_rate_limiter.check_otp_user(user_id)

    try:
        user_uuid = uuid.UUID(str(user_id))
    except ValueError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Usuário não encontrado")
    result = await db.execute(select(User).where(User.id == user_uuid))
    user = result.scalar_one_or_none()

    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Usuário não encontrado")

    method = getattr(user, "two_factor_method", "totp")
    otp_code = body.otp_code.strip()

    if method == "totp":
        secret = _segredo_totp(user)
        if not secret:
            raise HTTPException(status_code=400, detail="2FA TOTP não configurado corretamente")
        if not await _totp_aceito(db, user, secret, otp_code):
            auth_rate_limiter.record_otp_failure(user_id)
            remaining = auth_rate_limiter.get_otp_remaining_attempts(user_id)
            detail = "Código inválido. Verifique o app autenticador e tente novamente."
            if remaining > 0:
                detail += f" ({remaining} tentativa(s) restante(s) antes do bloqueio)"
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=detail,
            )

    elif method == "email":
        if not _verify_email_otp(user_id, otp_code):
            auth_rate_limiter.record_otp_failure(user_id)
            remaining = auth_rate_limiter.get_otp_remaining_attempts(user_id)
            detail = "Código inválido ou expirado. Solicite um novo código."
            if remaining > 0:
                detail += f" ({remaining} tentativa(s) restante(s) antes do bloqueio)"
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=detail,
            )
    else:
        raise HTTPException(status_code=400, detail="Método 2FA desconhecido")

    # OTP válido — reseta contador
    auth_rate_limiter.record_otp_success(user_id)

    # Segredo TOTP legado (texto puro): cifra agora que o login confirmou que
    # ele está certo. Sem chave do cofre no ambiente, fica como está.
    legado = getattr(user, "two_factor_secret", None)
    if method == "totp" and legado and not campo_cifrado.esta_cifrado(legado):
        novo = campo_cifrado.cifrar(legado, contexto=campo_cifrado.contexto_totp(user.id))
        if novo != legado:
            user.two_factor_secret = novo
            await db.commit()

    await log_audit_event(
        db=db,
        tenant_id=user.tenant_id,
        actor_user_id=user.id,
        actor_role=user.role.value,
        action="auth.login_2fa_success",
        entity_type="auth",
        ip_address=request.client.host if request and request.client else None,
        user_agent=request.headers.get("User-Agent") if request else None,
    )
    # SEC-M7: senha expirada só recebe o token de troca depois do código.
    if getattr(user, "password_expired", False):
        return _password_expired_response(user)
    return _build_auth_response(user, str(user.tenant_id))


# ─── Google OAuth ─────────────────────────────────────────────────────────────

@router.post("/google", response_model=Union[AuthResponse, MfaChallengeResponse, GoogleSignupRequired, PasswordExpiredResponse], summary="Google OAuth Login")
async def google_auth(
    body: GoogleAuthRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Union[AuthResponse, MfaChallengeResponse, GoogleSignupRequired, PasswordExpiredResponse]:
    """
    Login via Google OAuth.

    Conta existente: entra (ou MfaChallengeResponse se tiver 2FA).
    E-mail sem conta: GoogleSignupRequired — nada é criado aqui.
    """
    if not settings.GOOGLE_CLIENT_ID:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google OAuth não está configurado neste servidor",
        )

    # SEC-B3: mesmo limitador do login, por IP, em chave própria.
    rl_key = f"google:{get_client_ip(request)}"
    auth_rate_limiter.check_login_ip(rl_key)

    try:
        id_info = google_id_token.verify_oauth2_token(
            body.credential,
            google_requests.Request(),
            settings.GOOGLE_CLIENT_ID,
            clock_skew_in_seconds=10,
        )
    except ValueError as exc:
        logger.warning("Invalid Google token: %s", exc)
        auth_rate_limiter.record_login_failure(rl_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token Google inválido ou expirado",
        )

    google_email: str = id_info.get("email", "").lower().strip()
    google_name: str = id_info.get("name", "")

    if not google_email:
        auth_rate_limiter.record_login_failure(rl_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Não foi possível obter o e-mail da conta Google",
        )
    # O login casa pela conta existente com o mesmo e-mail: sem e-mail
    # verificado no Google, alguém entraria na conta de outra pessoa.
    if id_info.get("email_verified") is not True:
        auth_rate_limiter.record_login_failure(rl_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Confirme o e-mail da sua conta Google antes de entrar",
        )

    # SEC-A3: .all() — o mesmo e-mail em dois escritórios (legado de antes do
    # e-mail único) não pode virar 500 nem entrar na conta errada.
    result = await db.execute(select(User).where(func.lower(User.email) == google_email))
    users = result.scalars().all()
    if len(users) > 1:
        logger.warning("Login Google com e-mail em %d contas; recusado", len(users))
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Este e-mail está ligado a mais de uma conta no FiscWise. "
                "Fale com o suporte para separar os acessos."
            ),
            headers={"X-Error-Code": "EMAIL_IN_MULTIPLE_ACCOUNTS"},
        )
    existing_user = users[0] if users else None

    if existing_user:
        if not existing_user.is_active:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Conta inativa.")

        # SEC-M5: conta com e-mail não confirmado pode ter sido criada por
        # outra pessoa com este e-mail (pré-sequestro). O Google prova que
        # quem está aqui é o dono do e-mail: a senha antiga e o 2FA cadastrados
        # sem essa prova deixam de valer e as sessões abertas caem.
        if getattr(existing_user, "email_verified_at", None) is None:
            agora = datetime.now(timezone.utc)
            existing_user.hashed_password = get_password_hash(secrets.token_urlsafe(32))
            existing_user.password_expired = False
            existing_user.two_factor_enabled = False
            existing_user.two_factor_secret = None
            existing_user.two_factor_method = "none"
            existing_user.tokens_valid_after = agora.replace(microsecond=0)
            existing_user.email_verified_at = agora
            await db.commit()
            await log_audit_event(
                db=db,
                tenant_id=existing_user.tenant_id,
                actor_user_id=existing_user.id,
                actor_role=existing_user.role.value,
                action="auth.google_confirmed_email_password_reset",
                entity_type="auth",
                ip_address=get_client_ip(request),
                user_agent=request.headers.get("User-Agent") if request else None,
            )

        # ── 2FA gate (antes da senha expirada: SEC-M7) ────────────────────────
        if getattr(existing_user, "two_factor_enabled", False):
            return await _mfa_challenge(existing_user)

        if getattr(existing_user, "password_expired", False):
            return _password_expired_response(existing_user)

        await log_audit_event(
            db=db,
            tenant_id=existing_user.tenant_id,
            actor_user_id=existing_user.id,
            actor_role=existing_user.role.value,
            action="auth.login_google_success",
            entity_type="auth",
            ip_address=request.client.host if request and request.client else None,
            user_agent=request.headers.get("User-Agent") if request else None,
        )
        return _build_auth_response(existing_user, str(existing_user.tenant_id))

    # E-mail sem conta: NÃO cria escritório nem entrega acesso. Antes, o
    # primeiro login Google criava tenant + dono na hora, sem nome do
    # escritório, sem aceite dos Termos e sem escolher plano — a pessoa caía
    # direto no sistema. Agora devolve um token curto e o site leva para o
    # cadastro (/onboarding/register-google), igual ao cadastro por e-mail.
    return GoogleSignupRequired(
        signup_token=create_google_signup_token(google_email, google_name),
        email=google_email,
        full_name=google_name or None,
    )


# ─── 2FA Setup & Management (authenticated) ───────────────────────────────────

@router.get("/2fa/setup", response_model=Setup2FAResponse, summary="Generate 2FA TOTP Setup")
async def setup_2fa(
    current_user: User = Depends(get_current_user),
) -> Setup2FAResponse:
    """
    Generate a TOTP secret and QR code for Google/Microsoft Authenticator setup.

    The user must then call POST /auth/2fa/enable with the first OTP code to
    confirm and activate 2FA. The secret is NOT saved until enable is called.
    """
    secret = pyotp.random_base32()
    totp = pyotp.TOTP(secret)
    issuer = "FiscWise"
    otpauth_uri = totp.provisioning_uri(name=current_user.email, issuer_name=issuer)

    # Generate QR code as base64 PNG
    qr = qrcode.QRCode(box_size=6, border=2)
    qr.add_data(otpauth_uri)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    qr_base64 = base64.b64encode(buf.getvalue()).decode("utf-8")

    # Store secret temporarily in the response — frontend must pass it back to /enable
    return Setup2FAResponse(
        secret=secret,
        otpauth_uri=otpauth_uri,
        qr_code_base64=qr_base64,
        method="totp",
    )


@router.post("/2fa/enable", summary="Enable 2FA")
async def enable_2fa(
    body: Enable2FARequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Activate 2FA after the user scanned the QR code and confirmed the first OTP.

    For TOTP: the frontend must pass the secret from the /setup response back
    via a temporary storage (e.g., React state), plus the first valid OTP.
    For Email: generates and sends an OTP to the user's email.
    """
    if body.method == "totp":
        # The secret must be sent from the client (from the /setup step)
        # We validate the code against it before persisting
        # Since we cannot pass secret through this endpoint directly per the schema,
        # we need it embedded — add it to the request body
        raise HTTPException(
            status_code=400,
            detail="Use /auth/2fa/enable-totp para ativar TOTP com o segredo gerado."
        )

    elif body.method == "email":
        # Sem envio real o usuário ativaria um 2FA cujo código nunca chega e
        # ficaria trancado fora da conta.
        if not email_delivery_available():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="2FA por e-mail indisponível: envio de e-mail não configurado",
            )
        code = _generate_email_otp(str(current_user.id))
        sent = await send_email(
            to=current_user.email,
            subject="Ative a verificação em duas etapas — FiscWise",
            html=render_otp_email(code),
        )
        logger.info("2FA EMAIL SETUP OTP for user=%s [code redacted] sent=%s", current_user.id, sent)
        if not sent:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=_EMAIL_2FA_SEND_FAILED,
            )
        return {"message": "Código enviado para seu e-mail. Confirme com /auth/2fa/confirm-email."}

    raise HTTPException(status_code=400, detail="Método inválido. Use 'totp' ou 'email'.")


class EnableTOTPRequest(BaseModel):
    secret: str = Field(..., description="TOTP secret from /2fa/setup")
    otp_code: str = Field(..., min_length=6, max_length=6)


@router.post("/2fa/enable-totp", summary="Enable TOTP 2FA")
async def enable_totp_2fa(
    body: EnableTOTPRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Confirm and activate TOTP-based 2FA.

    Validates the first OTP code against the provided secret.
    Saves the secret and activates 2FA on success.
    """
    totp = pyotp.TOTP(body.secret)
    if not totp.verify(body.otp_code.strip(), valid_window=1):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Código inválido. Verifique o app autenticador e tente novamente.",
        )

    current_user.two_factor_enabled = True
    current_user.two_factor_secret = campo_cifrado.cifrar(
        body.secret, contexto=campo_cifrado.contexto_totp(current_user.id)
    )
    current_user.two_factor_method = "totp"
    await db.commit()
    await db.refresh(current_user)

    await log_audit_event(
        db=db,
        tenant_id=current_user.tenant_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
        action="auth.2fa_enabled_totp",
        entity_type="auth",
    )
    return {"message": "Autenticação de dois fatores (TOTP) ativada com sucesso!"}


class ConfirmEmailOTPRequest(BaseModel):
    otp_code: str = Field(..., min_length=6, max_length=6)


@router.post("/2fa/confirm-email", summary="Enable Email OTP 2FA")
async def confirm_email_2fa(
    body: ConfirmEmailOTPRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Confirm email OTP and activate email-based 2FA.
    """
    # Mesmo limite de tentativas do login 2FA: sem ele o código de 6 dígitos
    # podia ser testado à força enquanto valesse.
    auth_rate_limiter.check_otp_user(str(current_user.id))
    if not _verify_email_otp(str(current_user.id), body.otp_code.strip()):
        auth_rate_limiter.record_otp_failure(str(current_user.id))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Código inválido ou expirado. Solicite um novo código.",
        )

    current_user.two_factor_enabled = True
    current_user.two_factor_secret = None  # No secret needed for email method
    current_user.two_factor_method = "email"
    await db.commit()
    await db.refresh(current_user)

    await log_audit_event(
        db=db,
        tenant_id=current_user.tenant_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
        action="auth.2fa_enabled_email",
        entity_type="auth",
    )
    return {"message": "Autenticação de dois fatores por e-mail ativada com sucesso!"}


@router.post("/2fa/disable", summary="Disable 2FA")
async def disable_2fa(
    body: Disable2FARequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Desliga o 2FA. Exige a senha atual E o código do 2FA (SEC-M7): só a senha
    (ou um token roubado + senha vazada) não basta para tirar o segundo fator.

    Método e-mail: sem `otp_code`, envia o código e responde 400
    TWO_FACTOR_CODE_REQUIRED; a tela pede o código e chama de novo.
    """
    rl_key = f"2fa-disable:{current_user.id}"
    auth_rate_limiter.check_login_ip(rl_key)
    if not verify_password(body.current_password, current_user.hashed_password):
        auth_rate_limiter.record_login_failure(rl_key)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Senha atual incorreta",
        )

    method = getattr(current_user, "two_factor_method", "none")
    otp_code = (body.otp_code or "").strip()
    if getattr(current_user, "two_factor_enabled", False) and method == "totp":
        secret = _segredo_totp(current_user)
        # Segredo ilegível (chave do cofre trocada): o 2FA já não funciona;
        # a senha basta para desligar e cadastrar de novo.
        if secret:
            if not otp_code:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Informe o código do app autenticador para desligar a verificação em duas etapas.",
                    headers={"X-Error-Code": "TWO_FACTOR_CODE_REQUIRED"},
                )
            if not await _totp_aceito(db, current_user, secret, otp_code):
                auth_rate_limiter.record_login_failure(rl_key)
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Código 2FA incorreto",
                )
    elif getattr(current_user, "two_factor_enabled", False) and method == "email":
        if not otp_code:
            _cota_envio_codigo(current_user)
            await _send_login_otp_or_503(current_user)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Enviamos um código para o seu e-mail. Informe-o para desligar "
                    "a verificação em duas etapas."
                ),
                headers={"X-Error-Code": "TWO_FACTOR_CODE_REQUIRED"},
            )
        auth_rate_limiter.check_otp_user(str(current_user.id))
        if not _verify_email_otp(str(current_user.id), otp_code):
            auth_rate_limiter.record_otp_failure(str(current_user.id))
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Código inválido ou expirado. Solicite um novo código.",
            )

    current_user.two_factor_enabled = False
    current_user.two_factor_secret = None
    current_user.two_factor_method = "none"
    await db.commit()

    await log_audit_event(
        db=db,
        tenant_id=current_user.tenant_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
        action="auth.2fa_disabled",
        entity_type="auth",
    )
    return {"message": "Autenticação de dois fatores desativada."}


@router.get("/2fa/status", summary="Get 2FA Status")
async def get_2fa_status(current_user: User = Depends(get_current_user)):
    """Return current 2FA status for the authenticated user."""
    return {
        "two_factor_enabled": getattr(current_user, "two_factor_enabled", False),
        "two_factor_method": getattr(current_user, "two_factor_method", "none"),
    }


# ─── Other auth endpoints ─────────────────────────────────────────────────────

class LogoutRequest(BaseModel):
    # Token do dispositivo offline deste navegador: o logout o revoga (SEC-M6).
    device_token: Optional[str] = Field(None, max_length=4096)


@router.post("/logout", summary="User Logout")
async def logout(
    payload: Optional[LogoutRequest] = None,
    db: AsyncSession = Depends(get_db),
):
    """Logout. O token de acesso é stateless (o cliente o apaga); o token de
    dispositivo enviado no corpo é revogado no servidor, para não continuar
    renovando sessões depois da saída (SEC-M6). Sempre responde 200."""
    if payload is not None and payload.device_token:
        await _revogar_dispositivo_do_logout(db, payload.device_token)
    return {"message": "Você saiu da conta.", "detail": "Apague o token de acesso guardado no navegador."}


async def _revogar_dispositivo_do_logout(db: AsyncSession, device_token: str) -> None:
    from app.models.sync import SyncDevice  # import local: evita ciclo com o módulo de sync

    try:
        # Vencido também revoga: quem tem o token pode, no máximo, desligar o aparelho.
        claims = jwt.decode(
            device_token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM],
            options={"verify_exp": False},
        )
        if claims.get("type") != "device":
            return
        user_id = uuid.UUID(str(claims["sub"]))
        tenant_id = uuid.UUID(str(claims["tenant_id"]))
        device_id = uuid.UUID(str(claims["device_id"]))
    except (jwt.JWTError, KeyError, ValueError, TypeError):
        return

    await _set_current_tenant_context(db, tenant_id)
    device = await db.scalar(
        select(SyncDevice).where(
            SyncDevice.id == device_id,
            SyncDevice.tenant_id == tenant_id,
            SyncDevice.user_id == user_id,
        )
    )
    if device is None or device.revoked_at is not None:
        return
    device.revoked_at = datetime.now(timezone.utc)
    await db.commit()
    await log_audit_event(
        db=db, tenant_id=tenant_id, action="sync.device.revoke", entity_type="sync_device",
        actor_user_id=user_id, actor_role=str(claims.get("role") or ""), entity_id=device_id,
        after_data={"motivo": "logout"},
    )


@router.get("/me", summary="Get Current User Info")
async def get_me(current_user: User = Depends(get_current_user)):
    """Get current authenticated user information."""
    return {
        "id": str(current_user.id),
        "email": current_user.email,
        "full_name": current_user.full_name,
        "phone": getattr(current_user, "phone", None),
        "role": current_user.role.value,
        "tenant_id": str(current_user.tenant_id),
        "is_active": current_user.is_active,
        "created_at": current_user.created_at.isoformat(),
        "two_factor_enabled": getattr(current_user, "two_factor_enabled", False),
        "two_factor_method": getattr(current_user, "two_factor_method", "none"),
        "email_verified": getattr(current_user, "email_verified_at", None) is not None,
        "welcome_tour_seen": current_user.welcome_tour_seen_at is not None,
        "signup_complete": signup_complete(current_user.tenant),
        "equipe_fiscwise": bool(getattr(current_user, "equipe_fiscwise", False)),
    }


@router.post("/me/welcome-tour", summary="Mark welcome tour as seen")
async def mark_welcome_tour_seen(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """O tour de boas-vindas aparece só no primeiro acesso: concluído ou pulado, não volta sozinho."""
    if current_user.welcome_tour_seen_at is None:
        current_user.welcome_tour_seen_at = datetime.now(timezone.utc)
        await db.commit()
    return {"welcome_tour_seen": True}


_ESCRITORIO_SO_EQUIPE = "Só a equipe do escritório acessa estes dados."
_ESCRITORIO_SO_RESPONSAVEL = "Só o responsável ou um administrador pode alterar os dados do escritório."
DOCUMENTO_IMUTAVEL_CODE = "DOCUMENT_IMMUTABLE"
DOCUMENTO_IMUTAVEL_DETAIL = (
    "O CNPJ/CPF do escritório não pode ser alterado depois do cadastro. "
    "Se ele estiver errado, fale com o suporte."
)


@router.get("/tenant", summary="Get Current Tenant Info")
async def get_tenant(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # SEC-A2: cliente do portal não lê os dados do escritório (deps já barra
    # pela lista de rotas; aqui é a segunda trava).
    if current_user.role == UserRole.CLIENT:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_ESCRITORIO_SO_EQUIPE)
    result = await db.execute(select(Tenant).where(Tenant.id == current_user.tenant_id))
    tenant = result.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Escritório não encontrado")
    return {
        "id": str(tenant.id),
        "name": tenant.name,
        "document": tenant.document,
        "plan_slug": resolve_tenant_plan(tenant, current_user.email),
        "phone": getattr(tenant, "phone", None),
        "address": getattr(tenant, "address", None),
        "website": getattr(tenant, "website", None),
        "subscription_status": tenant.subscription_status.value,
        "created_at": tenant.created_at.isoformat(),
        "signup_complete": signup_complete(tenant),
        # Teste grátis: em_teste, trial_ends_at, trial_dias_restantes, acesso_expirado.
        **info_teste(tenant, current_user.email),
    }


class UpdateProfileRequest(BaseModel):
    full_name: Optional[str] = Field(None, min_length=2, max_length=255)
    phone: Optional[str] = Field(None, max_length=20)


@router.patch("/me", summary="Update User Profile")
async def update_me(
    body: UpdateProfileRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if body.full_name is not None:
        current_user.full_name = body.full_name
    if body.phone is not None:
        current_user.phone = body.phone
    await db.commit()
    await db.refresh(current_user)
    return {
        "id": str(current_user.id),
        "email": current_user.email,
        "full_name": current_user.full_name,
        "phone": getattr(current_user, "phone", None),
        "role": current_user.role.value,
    }


class UpdateTenantRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=255)
    document: Optional[str] = Field(None, max_length=32)
    phone: Optional[str] = Field(None, max_length=20)
    address: Optional[str] = Field(None, max_length=500)
    website: Optional[str] = Field(None, max_length=255)
    # NOTA DE SEGURANÇA: `plan_slug` foi removido de propósito. O plano é um
    # controle de receita/paywall e NÃO pode ser alterado por autoatendimento —
    # antes, qualquer usuário autenticado se auto-promovia a Premium de graça
    # (o paywall lê tenant.plan_slug). O plano só muda via webhook de pagamento
    # (billing_service) ou pelo endpoint de admin.


@router.patch("/tenant", summary="Update Tenant")
async def update_tenant(
    body: UpdateTenantRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # SEC-A2: só dono ou administrador; membro e cliente do portal não.
    if not current_user.is_admin_or_owner():
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_ESCRITORIO_SO_RESPONSAVEL)
    result = await db.execute(select(Tenant).where(Tenant.id == current_user.tenant_id))
    tenant = result.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Escritório não encontrado")
    if body.name is not None:
        tenant.name = body.name
    if body.document is not None and body.document.strip():
        # SEC-A2/SEC-M2: o documento é a chave do "um teste grátis por
        # CNPJ/CPF". Validado (só dígitos ASCII) e imutável depois do cadastro;
        # conta antiga sem documento válido pode gravar um, se estiver livre.
        from app.api.v1.endpoints.onboarding import _garantir_documento_livre, _normalizar_documento

        novo = _normalizar_documento(body.document)
        atual = somente_digitos(tenant.document)
        if validate_cpf_or_cnpj(atual):
            if novo != atual:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=DOCUMENTO_IMUTAVEL_DETAIL,
                    headers={"X-Error-Code": DOCUMENTO_IMUTAVEL_CODE},
                )
        else:
            await _garantir_documento_livre(db, novo, exceto_tenant_id=tenant.id)
            tenant.document = novo
    if body.phone is not None:
        tenant.phone = body.phone
    if body.address is not None:
        tenant.address = body.address
    if body.website is not None:
        tenant.website = body.website
    await db.commit()
    await db.refresh(tenant)
    return {
        "id": str(tenant.id),
        "name": tenant.name,
        "document": tenant.document,
        "plan_slug": resolve_tenant_plan(tenant, current_user.email),
        "phone": getattr(tenant, "phone", None),
        "address": getattr(tenant, "address", None),
        "website": getattr(tenant, "website", None),
        "subscription_status": tenant.subscription_status.value,
    }


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8)


@router.post("/change-password", summary="Change Password")
async def change_password(
    body: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Confere a senha atual com o mesmo limitador do login: um token roubado
    # não pode testar senhas à vontade para tomar a conta.
    rl_key = f"chpw:{current_user.id}"
    auth_rate_limiter.check_login_ip(rl_key)
    if not verify_password(body.current_password, current_user.hashed_password):
        auth_rate_limiter.record_login_failure(rl_key)
        raise HTTPException(status_code=400, detail="Senha atual incorreta")
    try:
        current_user.hashed_password = get_password_hash(body.new_password)
    except ValueError:
        raise HTTPException(status_code=400, detail="A senha deve ter no máximo 72 bytes.")
    auth_rate_limiter.record_login_success(rl_key)
    current_user.password_expired = False
    # Derruba sessões abertas com a senha antiga (token roubado deixa de valer);
    # esta sessão recebe um token novo.
    current_user.tokens_valid_after = datetime.now(timezone.utc).replace(microsecond=0)
    await db.commit()
    return {
        "message": "Senha alterada com sucesso",
        "access_token": create_access_token(
            user_id=str(current_user.id),
            tenant_id=str(current_user.tenant_id),
            role=current_user.role.value,
        ),
    }


# ─── Esqueci minha senha ──────────────────────────────────────────────────────
#
# Token: JWT de 1 h com purpose="password_reset" (recusado como access token em
# get_current_user) e impressão do hash da senha atual — ao redefinir, a
# impressão muda e o link morre (uso único). tokens_valid_after=now derruba as
# sessões abertas. Resposta do pedido é sempre a mesma (sem enumeração de
# e-mail) e o envio vai para background (o tempo de resposta também não
# denuncia se a conta existe).

_RESET_GENERIC_MESSAGE = (
    "Se houver uma conta com este e-mail, enviaremos um link para redefinir a senha."
)
_RESET_INVALID_TOKEN = "Link de redefinição inválido ou expirado. Solicite um novo."


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetConfirm(BaseModel):
    token: str = Field(..., min_length=1, max_length=2048)
    # Mesma política do cadastro/troca: mínimo 8; bcrypt aceita até 72 bytes.
    new_password: str = Field(..., min_length=8, max_length=128)


async def _send_password_reset_email(to: str, reset_link: str) -> None:
    sent = await send_email(
        to=to,
        subject="Redefinição de senha — FiscWise",
        html=render_password_reset_email(reset_link),
    )
    if not sent:
        logger.warning("Password reset e-mail NOT sent to=%s (envio indisponível ou falhou)", mask_email(to))


@router.get("/password-reset/available", summary="Password reset by e-mail available?")
async def password_reset_available():
    """A UI avisa quando a instalação não envia e-mail (sem Resend)."""
    return {"available": email_delivery_available()}


@router.post("/password-reset/request", summary="Request password reset link")
async def request_password_reset(
    body: PasswordResetRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    client_ip = get_client_ip(request)
    email = body.email.strip().lower()
    # Cada pedido conta (não só falhas): limita disparo de e-mail por IP e por
    # destinatário. Vale para e-mail existente ou não — não revela nada.
    try:
        for rl_key in (f"pwreset:ip:{client_ip}", f"pwreset:email:{email}"):
            auth_rate_limiter.check_login_ip(rl_key)
    except HTTPException as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail="Muitos pedidos de redefinição de senha. Aguarde alguns minutos e tente de novo.",
            headers=exc.headers,
        )
    for rl_key in (f"pwreset:ip:{client_ip}", f"pwreset:email:{email}"):
        auth_rate_limiter.record_login_failure(rl_key)

    if not email_delivery_available():
        logger.warning("Password reset solicitado mas envio de e-mail não está configurado (RESEND)")

    result = await db.execute(select(User).where(func.lower(User.email) == email))
    users = result.scalars().all()
    if len(users) == 1 and users[0].is_active:
        user = users[0]
        token = create_password_reset_token(str(user.id), user.hashed_password)
        reset_link = f"{settings.APP_URL.rstrip('/')}/redefinir-senha?token={token}"
        background_tasks.add_task(_send_password_reset_email, user.email, reset_link)
        await log_audit_event(
            db=db,
            tenant_id=user.tenant_id,
            actor_user_id=user.id,
            actor_role=user.role.value,
            action="auth.password_reset_requested",
            entity_type="auth",
            ip_address=client_ip,
            user_agent=request.headers.get("User-Agent"),
        )

    return {"message": _RESET_GENERIC_MESSAGE}


@router.post("/password-reset/confirm", summary="Confirm password reset")
async def confirm_password_reset(
    body: PasswordResetConfirm,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    client_ip = get_client_ip(request)
    rl_key = f"pwreset-confirm:{client_ip}"
    auth_rate_limiter.check_login_ip(rl_key)

    def _invalid() -> HTTPException:
        auth_rate_limiter.record_login_failure(rl_key)
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_RESET_INVALID_TOKEN)

    payload = decode_password_reset_token(body.token)
    if payload is None:
        raise _invalid()
    try:
        user_id = uuid.UUID(payload["sub"])
    except (ValueError, TypeError):
        raise _invalid()

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active or not password_reset_token_matches_user(payload, user):
        raise _invalid()

    if user.password_expired and verify_password(body.new_password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A senha nova precisa ser diferente da senha expirada.",
        )

    try:
        new_hash = get_password_hash(body.new_password)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A senha deve ter no máximo 72 bytes.",
        )

    user.hashed_password = new_hash
    user.password_expired = False
    # Derruba todas as sessões abertas (inclusive de quem tinha a senha antiga).
    user.tokens_valid_after = datetime.now(timezone.utc).replace(microsecond=0)
    await db.commit()
    auth_rate_limiter.record_login_success(rl_key)

    await log_audit_event(
        db=db,
        tenant_id=user.tenant_id,
        actor_user_id=user.id,
        actor_role=user.role.value,
        action="auth.password_reset_completed",
        entity_type="auth",
        ip_address=client_ip,
        user_agent=request.headers.get("User-Agent"),
    )
    return {"message": "Senha redefinida. Entre com a nova senha."}


# ─── Confirmação de e-mail (SEC-M5) ───────────────────────────────────────────

_VERIFY_INVALID = "Link de confirmação inválido ou expirado. Peça um novo na sua conta."


class EmailVerifyRequest(BaseModel):
    token: str = Field(..., min_length=1, max_length=2048)


@router.post("/verify-email", summary="Confirmar e-mail pelo link")
async def verify_email(
    body: EmailVerifyRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Público: o token veio no e-mail. Idempotente (link aberto duas vezes não falha)."""
    rl_key = f"verify-email:{get_client_ip(request)}"
    auth_rate_limiter.check_login_ip(rl_key)

    def _invalid() -> HTTPException:
        auth_rate_limiter.record_login_failure(rl_key)
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_VERIFY_INVALID)

    payload = _decode_email_verification_token(body.token)
    if payload is None:
        raise _invalid()
    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except (ValueError, TypeError):
        raise _invalid()
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if (
        user is None
        or not user.is_active
        or not hmac.compare_digest(str(payload["em"]), _email_fingerprint(user.email))
    ):
        raise _invalid()

    if user.email_verified_at is None:
        _marcar_email_confirmado(user)
        await db.commit()
        await log_audit_event(
            db=db,
            tenant_id=user.tenant_id,
            actor_user_id=user.id,
            actor_role=user.role.value,
            action="auth.email_verified",
            entity_type="auth",
            ip_address=get_client_ip(request),
            user_agent=request.headers.get("User-Agent"),
        )
    return {"email_verified": True, "message": "E-mail confirmado."}


@router.post("/verify-email/resend", summary="Reenviar o link de confirmação de e-mail")
async def resend_email_verification(
    current_user: User = Depends(get_current_user),
):
    if current_user.email_verified_at is not None:
        return {"email_verified": True, "sent": False, "message": "Seu e-mail já está confirmado."}
    auth_rate_limiter.hit_quota(
        f"verify-email-send:{current_user.id}", _RESEND_QUOTA_MAX, _RESEND_QUOTA_MINUTES,
        _RESEND_QUOTA_DETAIL,
    )
    if not email_delivery_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Envio de e-mail indisponível agora. Tente novamente mais tarde.",
        )
    sent = await enviar_confirmacao_email(str(current_user.id), current_user.email)
    if not sent:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Não foi possível enviar o e-mail de confirmação agora. Tente novamente em instantes.",
        )
    return {
        "email_verified": False,
        "sent": True,
        "message": "Enviamos um link de confirmação para o seu e-mail.",
    }
