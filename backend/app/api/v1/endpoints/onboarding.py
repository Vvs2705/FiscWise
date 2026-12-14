"""
Onboarding Endpoints for FiscWise

Handles public tenant registration and onboarding flow.
Creates tenant and owner user in a single atomic transaction.
"""

import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_rate_limiter import auth_rate_limiter, get_client_ip
from app.core.deps import executar_sem_escritorio, get_current_user, get_db, signup_complete
from app.core.plan_access import TRIAL_DAYS
from app.core.security import create_access_token, get_password_hash, verify_google_signup_token
from app.core.validators import somente_digitos, validate_cpf_or_cnpj
from app.models.billing import TenantSubscription
from app.models.plan import Plan
from app.models.tenant import Tenant, SubscriptionStatus
from app.models.user import User, UserRole
from app.schemas.onboarding import (
    CompleteSignupRequest,
    GoogleTenantRegistrationRequest,
    TenantRegistrationRequest,
)
from app.services.audit import log_audit_event
from app.schemas.token import AuthResponse, UserInfo


router = APIRouter()
logger = logging.getLogger(__name__)

# Teste grátis: todo escritório novo começa com 14 dias do Premium (ou do
# plano pago escolhido), sem cartão. Sem pagamento, a conta fica só leitura
# (plan_access.acesso_expirado). O plano Gratuito permanente deixou de existir
# em 13/11/2026.
TRIAL_PLAN_SLUG = "premium"

# v1.2 (13/11/2026): Termos passam a descrever o teste grátis no lugar do
# plano Gratuito.
# v1.3 (13/11/2026): cláusula das ofertas promocionais depois do teste.
# v1.4 (14/11/2026): exclusão automática com pelo menos 72 h de aviso.
# v1.5 (21/11/2026): DPA (operador), arrependimento CDC, IA e descrição fiel
# dos recursos (auditoria COMPLIANCE-40).
# v1.6 (21/11/2026): arrependimento com devolução integral em 7 dias para
# qualquer contratante (não só consumidor) e endereço da sede.
TERMS_VERSION = "v1.6"


EMAIL_EM_USO_CODE = "EMAIL_ALREADY_EXISTS"
# CAD-01 / SEC-B1: mesma frase no cadastro por senha e pelo Google, sem
# repetir o e-mail na resposta.
EMAIL_EM_USO_DETAIL = "Este e-mail já tem conta. Entre ou recupere a senha."
SENHA_LONGA_DETAIL = (
    "A senha pode ter no máximo 72 bytes (cerca de 72 letras sem acento). "
    "Escolha uma senha mais curta."
)

DOCUMENTO_INVALIDO_CODE = "INVALID_DOCUMENT"
DOCUMENTO_EM_USO_CODE = "DOCUMENT_ALREADY_USED"
DOCUMENTO_EM_USO_DETAIL = (
    "Este CNPJ/CPF já tem uma conta no FiscWise. "
    "Entre com o e-mail dessa conta ou fale com o suporte."
)


def _normalizar_documento(document: Optional[str]) -> str:
    """CNPJ/CPF obrigatório e válido → só dígitos 0-9 ASCII (um teste grátis
    por documento). Dígitos Unicode não contam (SEC-M2)."""
    digitos = somente_digitos(document)
    if not validate_cpf_or_cnpj(digitos):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="CNPJ ou CPF inválido. Confira os números e tente de novo.",
            headers={"X-Error-Code": DOCUMENTO_INVALIDO_CODE},
        )
    return digitos


def _documento_sem_mascara():
    """tenants.document sem pontuação, em SQL portátil (SQLite e Postgres):
    contas antigas podem ter o documento gravado com máscara."""
    return func.replace(
        func.replace(func.replace(func.replace(Tenant.document, ".", ""), "/", ""), "-", ""),
        " ", "",
    )


async def _garantir_documento_livre(
    db: AsyncSession, digitos: str, exceto_tenant_id: Optional[uuid.UUID] = None
) -> None:
    """Documento já usado por outro escritório → não ganha novo teste grátis."""
    consulta = select(Tenant.id).where(_documento_sem_mascara() == digitos)
    if exceto_tenant_id is not None:
        consulta = consulta.where(Tenant.id != exceto_tenant_id)
    # Sem o filtro de RLS: o documento é único no sistema inteiro.
    if (await executar_sem_escritorio(db, consulta.limit(1))).scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=DOCUMENTO_EM_USO_DETAIL,
            headers={"X-Error-Code": DOCUMENTO_EM_USO_CODE},
        )


async def _resolve_signup_plan(db: AsyncSession, plan_slug: Optional[str]) -> tuple[str, Optional[Plan]]:
    """Plano do teste grátis (validado contra os planos ativos).

    Sem plano (ou "free", de telas antigas) = teste do Premium. Todo cadastro
    ganha 14 dias de teste (TenantSubscription trialing). NUNCA concede plano
    pago sem essa janela — depois dela, só pagamento/admin mantém o plano.
    """
    chosen_slug = (plan_slug or TRIAL_PLAN_SLUG).strip().lower()
    if chosen_slug == "free":
        chosen_slug = TRIAL_PLAN_SLUG
    chosen_plan = (await db.execute(
        # Só plano com preço tem teste grátis: Enterprise é por contrato (admin).
        select(Plan).where(
            Plan.slug == chosen_slug, Plan.active.is_(True), Plan.price_monthly.is_not(None)
        )
    )).scalar_one_or_none()
    if chosen_plan is None and chosen_slug == TRIAL_PLAN_SLUG and plan_slug in (None, "", "free"):
        # Banco sem o plano do teste (instalação incompleta): cria a conta sem
        # teste, com os limites mínimos — nunca ganha plano pago de graça.
        logger.error("Plano '%s' do teste grátis não encontrado; cadastro sem teste", TRIAL_PLAN_SLUG)
        return "free", None
    if chosen_plan is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Plano '{chosen_slug}' inválido ou indisponível",
            headers={"X-Error-Code": "INVALID_PLAN"},
        )
    return chosen_slug, chosen_plan


def _add_trial_subscription(db: AsyncSession, tenant_id, plan: Plan, now_utc: datetime) -> None:
    db.add(TenantSubscription(
        tenant_id=tenant_id,
        plan_id=plan.id,
        status="trialing",
        trial_ends_at=now_utc + timedelta(days=TRIAL_DAYS),
        billing_provider="mercadopago",
        billing_cycle="mensal",
        amount=plan.price_monthly,
        currency="BRL",
    ))


async def _create_tenant_and_owner(
    db: AsyncSession,
    *,
    company_name: str,
    document: str,
    plan_slug: Optional[str],
    owner_email: str,
    hashed_password: str,
    owner_full_name: Optional[str],
    owner_phone: Optional[str],
    email_verified: bool = False,
) -> AuthResponse:
    """Cria escritório + dono numa transação só. Os termos já foram aceitos
    (o schema recusa terms_accepted=false). `document` já vem normalizado."""
    await _garantir_documento_livre(db, document)
    chosen_slug, chosen_plan = await _resolve_signup_plan(db, plan_slug)

    try:
        now_utc = datetime.now(timezone.utc)
        new_tenant = Tenant(
            name=company_name,
            document=document,
            subscription_status=SubscriptionStatus.TRIAL,
            plan_slug=chosen_slug,
            terms_accepted_at=now_utc,
            terms_version=TERMS_VERSION,
        )
        db.add(new_tenant)
        await db.flush()

        if chosen_plan is not None:
            _add_trial_subscription(db, new_tenant.id, chosen_plan, now_utc)

        new_owner = User(
            tenant_id=new_tenant.id,
            email=owner_email,
            hashed_password=hashed_password,
            full_name=owner_full_name,
            phone=owner_phone,
            role=UserRole.OWNER,
            is_active=True,
            email_verified_at=now_utc if email_verified else None,
        )
        db.add(new_owner)
        await db.commit()
        await db.refresh(new_tenant)
        await db.refresh(new_owner)

        access_token = create_access_token(
            user_id=str(new_owner.id),
            tenant_id=str(new_tenant.id),
            role=new_owner.role.value,
        )
        return AuthResponse(
            access_token=access_token,
            token_type="bearer",
            tenant_id=str(new_tenant.id),
            user=UserInfo(
                id=str(new_owner.id),
                email=new_owner.email,
                full_name=owner_full_name,
                phone=owner_phone,
                role=new_owner.role.value,
            ),
        )

    except IntegrityError:
        await db.rollback()
        logger.warning("Tenant registration failed due to integrity constraint", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Estes dados já estão em uso por outra conta. Entre ou fale com o suporte.",
            headers={"X-Error-Code": "REGISTRATION_CONFLICT"}
        )
    except Exception:
        await db.rollback()
        logger.error("Tenant registration failed", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Não foi possível criar a sua conta agora. Tente novamente em instantes.",
            headers={"X-Error-Code": "REGISTRATION_FAILED"}
        )


# EML-03: e-mail de boas-vindas ao concluir o cadastro. Texto aprovado pelo
# dono em 14/12/2026 (D-09); está em email_service.render_boas_vindas_email.
ENVIAR_BOAS_VINDAS_NO_CADASTRO = True


async def _plano_do_teste(db: AsyncSession, tenant_id) -> Optional[str]:
    """Nome do plano do teste grátis do escritório, ou None se não está em teste."""
    return (
        await db.execute(
            select(Plan.name)
            .join(TenantSubscription, TenantSubscription.plan_id == Plan.id)
            .where(
                TenantSubscription.tenant_id == tenant_id,
                TenantSubscription.status == "trialing",
            )
            .limit(1)
        )
    ).scalar_one_or_none()


async def enviar_boas_vindas(email: str, nome: Optional[str], plano_teste: Optional[str]) -> bool:
    """Envia as boas-vindas (em background, depois da resposta)."""
    from app.core.config import settings
    from app.services import email_service

    assunto, html = email_service.render_boas_vindas_email(
        nome or "", f"{settings.APP_URL.rstrip('/')}/painel", TRIAL_DAYS, plano_teste,
    )
    sent = await email_service.send_email(to=email, subject=assunto, html=html)
    if not sent:
        logger.warning("Boas-vindas NÃO enviadas")
    return sent


async def _agendar_boas_vindas(
    background_tasks: BackgroundTasks,
    db: AsyncSession,
    tenant_id,
    email: str,
    nome: Optional[str],
) -> None:
    if not ENVIAR_BOAS_VINDAS_NO_CADASTRO:
        return
    try:
        plano_teste = await _plano_do_teste(db, tenant_id)
    except Exception:
        logger.warning("Boas-vindas: plano do teste não lido", exc_info=True)
        return
    background_tasks.add_task(enviar_boas_vindas, email, nome, plano_teste)


async def _email_ja_cadastrado(db: AsyncSession, email: str) -> bool:
    """E-mail em qualquer escritório, sem diferenciar maiúsculas (SEC-A3)."""
    return (
        await db.execute(select(User.id).where(func.lower(User.email) == email).limit(1))
    ).first() is not None


def _email_em_uso() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=EMAIL_EM_USO_DETAIL,
        headers={"X-Error-Code": EMAIL_EM_USO_CODE},
    )


@router.post("/register", response_model=AuthResponse, summary="Register New Tenant")
async def register_tenant(
    registration: TenantRegistrationRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db)
) -> AuthResponse:
    """
    Public endpoint for tenant registration (onboarding).
    
    Creates a new tenant (company) and its owner user in a single atomic transaction.
    This is the entry point for new customers signing up for the platform.
    
    Process:
    1. Validates that email is not already registered
    2. Creates Tenant record with TRIAL subscription status
    3. Creates Owner User record linked to the tenant
    4. Commits both in a single transaction (atomic operation)
    
    Args:
        registration: Tenant registration data (company info + owner credentials)
        db: Database session dependency
        
    Returns:
        TenantRegistrationResponse: Success message with tenant_id and user_id
        
    Raises:
        HTTPException: 400 if email is already registered
        HTTPException: 500 if database transaction fails
    """
    
    # Cadastro público: sem limite, dava para criar escritórios em massa e
    # testar quais e-mails existem. Mesmo teto do login, por IP, em chave própria.
    rl_key = f"register:{get_client_ip(request)}"
    auth_rate_limiter.check_login_ip(rl_key)
    auth_rate_limiter.record_login_failure(rl_key)

    owner_email = str(registration.owner_email).strip().lower()

    # SEC-B1: o hash roda ANTES de olhar se o e-mail existe, para o tempo de
    # resposta não denunciar conta cadastrada. CAD-01: senha acima de 72 bytes
    # (limite do bcrypt) vira 422 em português, não 500.
    try:
        hashed_password = get_password_hash(registration.owner_password)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=SENHA_LONGA_DETAIL,
            headers={"X-Error-Code": "PASSWORD_TOO_LONG"},
        )

    if await _email_ja_cadastrado(db, owner_email):
        raise _email_em_uso()

    documento = _normalizar_documento(registration.document)
    response = await _create_tenant_and_owner(
        db,
        company_name=registration.company_name,
        document=documento,
        plan_slug=registration.plan_slug,
        owner_email=owner_email,
        hashed_password=hashed_password,
        owner_full_name=registration.owner_full_name,
        owner_phone=registration.owner_phone,
    )
    # SEC-M5: a conta nasce com e-mail NÃO confirmado. O link de confirmação
    # sai em background quando a página do site existir (flag em auth.py).
    from app.api.v1.endpoints import auth as auth_endpoints

    if auth_endpoints.ENVIAR_CONFIRMACAO_NO_CADASTRO:
        background_tasks.add_task(
            auth_endpoints.enviar_confirmacao_email, response.user.id, owner_email
        )
    await _agendar_boas_vindas(
        background_tasks, db, uuid.UUID(response.tenant_id), owner_email, registration.owner_full_name
    )
    return response


@router.post("/register-google", response_model=AuthResponse, summary="Register New Tenant (Google)")
async def register_tenant_google(
    registration: GoogleTenantRegistrationRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    """Conclui o primeiro acesso com Google: cria escritório + dono.

    O e-mail vem do signup_token (emitido por /auth/google só depois de o
    Google confirmar o e-mail), nunca do corpo da requisição.
    """
    rl_key = f"register:{get_client_ip(request)}"
    auth_rate_limiter.check_login_ip(rl_key)
    auth_rate_limiter.record_login_failure(rl_key)

    verified = verify_google_signup_token(registration.signup_token)
    if verified is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessão do Google expirada. Entre com o Google novamente.",
            headers={"X-Error-Code": "GOOGLE_SIGNUP_EXPIRED"},
        )
    email, google_name = verified

    if await _email_ja_cadastrado(db, email):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Este e-mail já tem conta. Entre com o Google pela tela de login.",
            headers={"X-Error-Code": EMAIL_EM_USO_CODE},
        )

    documento = _normalizar_documento(registration.document)
    response = await _create_tenant_and_owner(
        db,
        company_name=registration.company_name,
        document=documento,
        plan_slug=registration.plan_slug,
        owner_email=email,
        # Conta Google não usa senha: hash de um valor aleatório descartado.
        hashed_password=get_password_hash(os.urandom(32).hex()),
        owner_full_name=(registration.owner_full_name or google_name or None),
        owner_phone=registration.owner_phone,
        # O signup_token só sai depois de o Google confirmar o e-mail.
        email_verified=True,
    )
    await log_audit_event(
        db=db,
        tenant_id=uuid.UUID(response.tenant_id),
        actor_user_id=uuid.UUID(response.user.id),
        actor_role=response.user.role,
        action="auth.register_google_success",
        entity_type="auth",
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
    )
    await _agendar_boas_vindas(
        background_tasks, db, uuid.UUID(response.tenant_id), email, response.user.full_name
    )
    return response


@router.post("/complete-signup", summary="Complete signup of an existing tenant")
async def complete_signup(
    body: CompleteSignupRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Escritório criado sem cadastro completo (antigo login Google automático
    ou contas antigas): o dono informa o escritório e aceita os Termos.

    Sem assinatura, o escritório ganha o teste grátis de 14 dias.
    """
    tenant = current_user.tenant
    if signup_complete(tenant):
        return {"signup_complete": True}
    if current_user.role != UserRole.OWNER:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Só o responsável pelo escritório pode concluir o cadastro.",
        )

    documento = _normalizar_documento(body.document)
    await _garantir_documento_livre(db, documento, exceto_tenant_id=tenant.id)
    tenant.name = body.company_name.strip()
    tenant.document = documento
    if tenant.subscription is None:
        # Sem assinatura: começa o teste grátis (o Gratuito não existe mais).
        slug, plano = await _resolve_signup_plan(db, None)
        tenant.plan_slug = slug
        if plano is not None:
            _add_trial_subscription(db, tenant.id, plano, datetime.now(timezone.utc))
    if body.owner_full_name:
        current_user.full_name = body.owner_full_name.strip()
    if body.owner_phone:
        current_user.phone = body.owner_phone.strip()
    tenant.terms_accepted_at = datetime.now(timezone.utc)
    tenant.terms_version = TERMS_VERSION
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=DOCUMENTO_EM_USO_DETAIL,
            headers={"X-Error-Code": DOCUMENTO_EM_USO_CODE},
        )

    await log_audit_event(
        db=db,
        tenant_id=current_user.tenant_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
        action="auth.signup_completed",
        entity_type="auth",
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
    )
    await _agendar_boas_vindas(
        background_tasks, db, current_user.tenant_id, current_user.email, current_user.full_name
    )
    return {"signup_complete": True}


@router.get("/health", summary="Onboarding Health Check")
async def onboarding_health():
    """
    Health check endpoint for onboarding service.
    
    Returns:
        dict: Status message
    """
    return {
        "status": "Onboarding service operational",
        "endpoint": "/api/v1/onboarding/register"
    }
