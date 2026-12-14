"""Rotas de admin do FiscWise: plano do escritório e operações da equipe.

Desligadas por padrão. Para usar (ex.: ativar um Enterprise, DEPLOY.md seção
"Ativar um contrato Enterprise"): ADMIN_EMERGENCY_TOKEN no Secret Manager e
ADMIN_OPERATIONS_ALLOWED=true só pelo tempo da operação; depois, desligar.

As rotas de correção de enum (fix-enum-case, fix-enum-case-raw) foram
removidas em 24/05/2026: o problema foi resolvido pela migração
20260520_fix_enum_case.
"""

import os
import hmac
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status, Request
from sqlalchemy import func
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel as PydanticBaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select as sa_select

from app.core.auth_rate_limiter import get_client_ip
from app.core.deps import get_db
from app.models.tenant import Tenant
from app.models.user import User as UserModel

router = APIRouter()
logger = logging.getLogger(__name__)

ADMIN_TOKEN = os.getenv("ADMIN_EMERGENCY_TOKEN")
ADMIN_OPERATIONS_ALLOWED = os.getenv("ADMIN_OPERATIONS_ALLOWED", "false").lower() == "true"

security = HTTPBearer(auto_error=False)


def _get_client_ip(request: Request) -> str:
    # Mesmo IP confiável do limitador de login (última entrada do
    # X-Forwarded-For, que o Cloud Run acrescenta): a primeira é escolhida
    # pelo cliente e deixava forjar o IP registrado nos alertas de admin.
    return get_client_ip(request)


async def verify_admin_token(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security)
) -> str:
    if not ADMIN_OPERATIONS_ALLOWED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operações de admin desligadas nesta instalação.",
        )

    ip = _get_client_ip(request) if request else "desconhecido"
    if not credentials:
        logger.warning("Rota de admin chamada sem Authorization (ip %s)", ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Cabeçalho Authorization ausente.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not ADMIN_TOKEN:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Token de admin não configurado.",
        )

    if not hmac.compare_digest(credentials.credentials, ADMIN_TOKEN):
        logger.warning("Token de admin inválido (ip %s)", ip)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token de admin inválido.")

    return credentials.credentials


# ---------------------------------------------------------------------------
# Plan management
# ---------------------------------------------------------------------------

class SetPlanRequest(PydanticBaseModel):
    email: str
    plan_slug: str  # "free" | "essencial" | "intermediario" | "premium" | "enterprise"


async def _usuario_por_email(db: AsyncSession, email: str):
    """Usuário pelo e-mail, sem diferenciar maiúsculas e espaços nas pontas."""
    normalizado = (email or "").strip().lower()
    return (
        await db.execute(sa_select(UserModel).where(func.lower(UserModel.email) == normalizado))
    ).scalars().first()


def _cobranca_viva(sub) -> bool:
    """Ainda há cobrança no gateway: recorrência não cancelada ou pré-pago em vigor."""
    from datetime import datetime, timezone

    if sub.status == "cancelled":
        return False
    if sub.provider_subscription_id and sub.cancelled_at is None:
        return True
    fim = sub.current_period_end
    if fim is not None and fim.tzinfo is None:
        fim = fim.replace(tzinfo=timezone.utc)
    return sub.status in ("active", "past_due") and fim is not None and fim > datetime.now(timezone.utc)


async def _ativar_contrato_enterprise(db: AsyncSession, tenant: Tenant) -> None:
    """Assinatura do escritório vira contrato manual ativo no plano Enterprise.

    Escritório sem linha em tenant_subscriptions (conta antiga) não precisa:
    o plan_slug gravado vale sem vencimento. Assinatura paga em outro meio
    (ex.: Mercado Pago) ainda ativa é recusada, para não cobrar duas vezes.
    """
    from app.models.billing import TenantSubscription
    from app.models.plan import Plan
    from app.models.tenant import SubscriptionStatus

    sub = await db.scalar(
        sa_select(TenantSubscription).where(TenantSubscription.tenant_id == tenant.id)
    )
    if sub is None:
        return

    if sub.billing_provider not in (None, "manual") and _cobranca_viva(sub):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"O escritório tem cobrança ativa em '{sub.billing_provider}'. "
                "Cancele essa cobrança antes de passar para o Enterprise."
            ),
        )

    plan = await db.scalar(sa_select(Plan).where(Plan.slug == "enterprise"))
    if plan is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="O plano 'enterprise' não existe na tabela plans desta instalação.",
        )

    sub.plan_id = plan.id
    sub.status = "active"
    sub.billing_provider = "manual"
    # Sem vínculo com a cobrança antiga: um aviso atrasado do Mercado Pago não
    # encontra mais esta assinatura pelo id da recorrência.
    sub.provider_subscription_id = None
    sub.provider_customer_id = None
    sub.amount = None
    sub.billing_cycle = "mensal"
    sub.cancelled_at = None
    sub.current_period_end = None
    tenant.subscription_status = SubscriptionStatus.ACTIVE


@router.post("/set-plan-by-email", summary="Admin: troca o plano do escritório pelo e-mail de um usuário")
async def set_plan_by_email(
    body: SetPlanRequest,
    request: Request,
    token: str = Depends(verify_admin_token),
    db: AsyncSession = Depends(get_db),
):
    """Troca o plan_slug do escritório do usuário com este e-mail.

    Enterprise é fechado por contrato (sem checkout): além do plan_slug, a
    assinatura do escritório passa a "active" com cobrança "manual" no plano
    Enterprise. Sem isso o teste grátis vencia e o escritório virava só leitura
    mesmo com o contrato assinado.
    """
    VALID_PLANS = {"free", "essencial", "intermediario", "premium", "enterprise"}
    if body.plan_slug not in VALID_PLANS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"plan_slug inválido: '{body.plan_slug}'. Valores aceitos: {sorted(VALID_PLANS)}",
        )

    user = await _usuario_por_email(db, body.email)
    if not user:
        raise HTTPException(status_code=404, detail="Nenhum usuário com este e-mail.")

    tenant_result = await db.execute(sa_select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = tenant_result.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Nenhum escritório para este usuário.")

    if body.plan_slug == "enterprise":
        await _ativar_contrato_enterprise(db, tenant)

    old_plan = tenant.plan_slug
    tenant.plan_slug = body.plan_slug
    await db.commit()
    await db.refresh(tenant)

    logger.info(
        "[ADMIN] plano do escritório %s trocado: %r -> %r (ip %s)",
        tenant.id, old_plan, body.plan_slug, _get_client_ip(request),
    )

    return {
        "status": "updated",
        "email": user.email,
        "tenant_id": str(tenant.id),
        "old_plan": old_plan,
        "new_plan": tenant.plan_slug,
    }


@router.post("/cache/invalidate", summary="Admin: limpa o cache de planos e regras")
async def invalidate_catalog_cache(
    request: Request,
    token: str = Depends(verify_admin_token),
):
    """Use depois de alterar `plans` ou `obligation_rules` direto no banco (seed,
    SQL manual). Sem isso, a mudança aparece em até 5 minutos."""
    from app.core.ttl_cache import invalidate_all

    invalidate_all()
    logger.info("[ADMIN] cache de catálogo invalidado por %s", _get_client_ip(request))
    return {"status": "invalidated", "caches": ["plans", "obligation_rules"]}


@router.get("/tenant-by-email", summary="Admin: dados do escritório pelo e-mail de um usuário")
async def get_tenant_by_email(
    email: str,
    request: Request,
    token: str = Depends(verify_admin_token),
    db: AsyncSession = Depends(get_db),
):
    """Dados do escritório (inclusive o plan_slug) do usuário com este e-mail."""
    user = await _usuario_por_email(db, email)
    if not user:
        raise HTTPException(status_code=404, detail="Nenhum usuário com este e-mail.")

    tenant_result = await db.execute(sa_select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = tenant_result.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Nenhum escritório para este usuário.")

    return {
        "email": user.email,
        "tenant_id": str(tenant.id),
        "tenant_name": tenant.name,
        "plan_slug": tenant.plan_slug,
        "subscription_status": tenant.subscription_status.value,
    }


# ---------------------------------------------------------------------------
# LGPD: executar o pedido de exclusão do dono (POST /account/delete)
# ---------------------------------------------------------------------------

class ExclusaoLgpdRequest(PydanticBaseModel):
    tenant_id: str
    # Nome do escritório digitado de novo: evita apagar o escritório errado.
    confirmar_nome: str
    # False (padrão) = só a prévia, com a contagem por tabela.
    executar: bool = False


@router.post("/lgpd/exclusao", summary="Admin: executa o pedido LGPD de exclusão de um escritório")
async def executar_exclusao_lgpd(
    body: ExclusaoLgpdRequest,
    request: Request,
    token: str = Depends(verify_admin_token),
    db: AsyncSession = Depends(get_db),
):
    """Exclui os dados de um escritório que pediu exclusão (LGPD art. 18, VI).

    Mesma exclusão da rotina de contas vencidas (services/exclusao_dados):
    apaga linhas e arquivos do escritório, anonimiza os usuários, mantém o
    histórico de cobrança e os registros de acesso por 6 meses.

    Só vale para escritório com `deletion_requested_at` (pedido feito pelo
    dono). Sem `executar=true` devolve só a prévia. Não tem volta: antes de
    executar, confirme que o escritório exportou o que precisa guardar.
    """
    import uuid as _uuid
    from datetime import datetime, timezone

    from app.services import exclusao_dados

    try:
        tenant_id = _uuid.UUID(body.tenant_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="tenant_id inválido")
    tenant = (await db.execute(sa_select(Tenant).where(Tenant.id == tenant_id))).scalar_one_or_none()
    if tenant is None:
        raise HTTPException(status_code=404, detail="Escritório não encontrado")
    if tenant.deletion_requested_at is None:
        raise HTTPException(status_code=409, detail="Este escritório não pediu exclusão.")
    if tenant.dados_excluidos_em is not None:
        return {"status": "ja_excluido", "excluido_em": tenant.dados_excluidos_em.isoformat()}
    if body.confirmar_nome.strip() != (tenant.name or "").strip():
        raise HTTPException(status_code=400, detail="O nome digitado não confere com o do escritório.")

    if not body.executar:
        return {
            "status": "previa",
            "tenant_id": str(tenant.id),
            "pedido_em": tenant.deletion_requested_at.isoformat(),
            "linhas_por_tabela": await exclusao_dados.contar_linhas(db, tenant.id),
        }

    resumo = await exclusao_dados.excluir(db, tenant, datetime.now(timezone.utc))
    await db.commit()
    logger.warning("[ADMIN] exclusao_lgpd tenant=%s ip=%s resumo=%s", tenant.id, _get_client_ip(request), resumo)
    from app.services.audit import log_audit_event

    await log_audit_event(
        db=db, tenant_id=tenant.id, action="lgpd.exclusao_a_pedido", entity_type="tenant",
        entity_id=tenant.id, actor_role="admin", after_data=resumo,
    )
    return {"status": "excluido", "tenant_id": str(tenant.id), "resumo": resumo}
