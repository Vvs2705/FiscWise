"""Cobrança do FiscWise: assinatura, checkout e webhook do Mercado Pago.

O único gateway é o Mercado Pago (Checkout Pro: assinatura mensal no cartão e
cobrança única dos ciclos pré-pagos). A rota antiga do Asaas foi removida
(SEC-B11 + PLA-07, decisão D-10). Enterprise é contrato manual, ativado pelo
admin (set-plan-by-email), e nenhum aviso do gateway muda um contrato manual.
"""

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_current_user, get_db
from decimal import Decimal

from app.models.billing import BillingWebhookEvent, RetentionOffer, TenantSubscription
from app.models.plan import Plan
from app.models.tenant import Tenant, SubscriptionStatus
from app.models.user import User
from app.core.pricing import CICLOS_VALIDOS, get_ciclo, preco_oferta, valores_aceitos
from app.services.oferta import (
    STATUS_ACEITA,
    STATUS_ENVIADA,
    oferta_vigente,
    planos_da_oferta,
    precos_da_oferta,
    reajustar_para_preco_cheio,
    reason_oferta_mensal,
)
from app.services.troca_plano import (
    aplicar_troca,
    eh_downgrade,
    limpar_troca,
    periodo_pago_em_curso,
)
from app.services.mercadopago import (
    GatewayNaoConfiguradoError,
    GatewayPagamentoError,
    gateway,
    valor_centavos,
    validar_assinatura_webhook,
)

logger = logging.getLogger(__name__)

# Texto fixo ao usuário: o motivo real (ex.: token ausente) fica só no log.
_COBRANCA_INDISPONIVEL = "A cobrança está indisponível no momento. Tente de novo mais tarde."
router = APIRouter(prefix="/billing", tags=["Billing"])

# Campos que denunciam dados de cartão chegando ao servidor (Checkout Pro NÃO
# deve receber PAN/CVV — o cliente paga no ambiente hospedado do Mercado Pago).
_CAMPOS_CARTAO = {
    "card_number", "cardnumber", "numero_cartao", "cvv", "cvc", "security_code",
    "card_cvv", "expiration", "card", "cartao",
}


# ─── Schemas ──────────────────────────────────────────────────────────────────

class SubscriptionOut(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    plan_id: uuid.UUID
    billing_provider: Optional[str]
    status: str
    current_period_end: Optional[str]
    trial_ends_at: Optional[str]
    amount: Optional[str]
    currency: str
    created_at: str
    billing_cycle: str = "mensal"
    # Preenchido quando o dono pediu o cancelamento: o acesso pago continua
    # até current_period_end e não há nova cobrança.
    cancelled_at: Optional[str] = None
    # Troca para um plano mais barato agendada para o fim do período pago.
    pending_plan_slug: Optional[str] = None
    pending_plan_name: Optional[str] = None
    pending_billing_cycle: Optional[str] = None
    pending_change_at: Optional[str] = None
    # Troca mensal (só o valor da recorrência muda) pode ser desfeita; a de um
    # pré-pago já pago, não.
    pending_cancelavel: bool = False


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _fmt(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


async def _refletir_plano_no_tenant(db: AsyncSession, sub: TenantSubscription) -> None:
    """Ativação paga confirmada → tenant.plan_slug = slug do plano da assinatura.

    O paywall lê tenants.plan_slug (plan_access); sem isso o cliente paga e
    continua no plano antigo. Suspensão NÃO mexe no tenant: o enforcement em
    plan_access.effective_plan_slug já degrada para free.

    PLA-01: plano inativo ou sem preço nunca é gravado no escritório (um slug
    sem nível no paywall deixava a conta só leitura).
    """
    plano = (
        await db.execute(select(Plan).where(Plan.id == sub.plan_id))
    ).scalar_one_or_none()
    if not _plano_pago_ativo(plano):
        logger.warning("refletir_plano_ignorado sub=%s plano=%s", sub.id, getattr(plano, "slug", None))
        return
    plan_slug = plano.slug
    tenant = (
        await db.execute(select(Tenant).where(Tenant.id == sub.tenant_id))
    ).scalar_one_or_none()
    if tenant is not None:
        tenant.plan_slug = plan_slug
        tenant.subscription_status = SubscriptionStatus.ACTIVE


class _RevisaoManual(Exception):
    """Aviso do gateway que não pode ser aplicado sozinho.

    O webhook responde 200 (o Mercado Pago não precisa repetir), não muda a
    assinatura e grava o motivo no evento (billing_webhook_events.error_message)
    para a equipe conferir à mão.
    """


def _plano_pago_ativo(plano: Optional[Plan]) -> bool:
    """PLA-01: só plano ativo e com preço maior que zero é vendido."""
    return (
        plano is not None
        and bool(getattr(plano, "active", False))
        and plano.price_monthly is not None
        and Decimal(str(plano.price_monthly)) > 0
    )


def _moeda_ok(dados: dict) -> bool:
    """SEC-B8: o FiscWise só cobra em real."""
    return str((dados or {}).get("currency_id") or "").strip().upper() == "BRL"


def _centavos(valor: object) -> int:
    try:
        return int(round(float(valor or 0) * 100))
    except (TypeError, ValueError):
        return 0


def _data_gateway(dados: dict, *chaves: str) -> datetime:
    """Data informada pelo Mercado Pago (ISO-8601); sem ela, agora."""
    for chave in chaves:
        bruto = (dados or {}).get(chave)
        if not bruto:
            continue
        try:
            return _aware(datetime.fromisoformat(str(bruto).replace("Z", "+00:00")))
        except ValueError:
            continue
    return datetime.now(timezone.utc)


def _oferta_valida(oferta: Optional[RetentionOffer], momento: datetime,
                   preapproval_id: Optional[str] = None) -> bool:
    """SEC-B9: desconto de reconquista só vale se ainda estava vigente.

    Vigente = enviada e não usada, com `expires_at` depois do momento do
    pagamento (data do gateway). Uma oferta já aceita só vale de novo para a
    mesma recorrência (aviso repetido da autorização).
    """
    if oferta is None:
        return False
    if oferta.accepted_at is not None:
        return bool(preapproval_id) and oferta.preapproval_id == preapproval_id
    if oferta.status != STATUS_ENVIADA:
        return False
    fim = _aware(oferta.expires_at)
    return fim is not None and momento <= fim


def _sub_out(sub: TenantSubscription, pendente: Optional[Plan] = None) -> SubscriptionOut:
    tem_troca = pendente is not None and sub.pending_plan_id is not None
    return SubscriptionOut(
        id=sub.id,
        tenant_id=sub.tenant_id,
        plan_id=sub.plan_id,
        billing_provider=sub.billing_provider,
        status=sub.status,
        current_period_end=_fmt(sub.current_period_end),
        trial_ends_at=_fmt(sub.trial_ends_at),
        amount=str(sub.amount) if sub.amount else None,
        currency=sub.currency,
        created_at=sub.created_at.isoformat(),
        billing_cycle=sub.billing_cycle or "mensal",
        cancelled_at=_fmt(sub.cancelled_at),
        pending_plan_slug=pendente.slug if tem_troca else None,
        pending_plan_name=pendente.name if tem_troca else None,
        pending_billing_cycle=sub.pending_billing_cycle if tem_troca else None,
        pending_change_at=_fmt(sub.pending_change_at) if tem_troca else None,
        pending_cancelavel=bool(tem_troca and _troca_e_so_do_valor_mensal(sub)),
    )


def _troca_e_so_do_valor_mensal(sub: TenantSubscription) -> bool:
    """Troca agendada no mensal: a mesma recorrência passa a cobrar o valor novo."""
    return (
        sub.pending_plan_id is not None
        and sub.pending_billing_cycle == "mensal"
        and sub.billing_cycle == "mensal"
        and bool(sub.provider_subscription_id)
    )


async def _sub_out_completo(db: AsyncSession, sub: TenantSubscription) -> SubscriptionOut:
    pendente = await db.get(Plan, sub.pending_plan_id) if sub.pending_plan_id else None
    return _sub_out(sub, pendente)


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is not None and dt.tzinfo is None:  # SQLite devolve datetimes naive
        return dt.replace(tzinfo=timezone.utc)
    return dt


def montar_referencia(sub_id: uuid.UUID, plan_slug: str, ciclo: str,
                      oferta_id: Optional[uuid.UUID] = None) -> str:
    """external_reference do checkout: `<id da assinatura>|<plano>|<ciclo>`.

    Com a oferta de reconquista, um 4º campo `<id da oferta>`: o webhook só
    aceita o valor promocional se essa oferta existir e for do escritório.
    """
    base = f"{sub_id}|{plan_slug}|{ciclo}"
    return f"{base}|{oferta_id}" if oferta_id else base


def ler_oferta_da_referencia(ref: object) -> Optional[uuid.UUID]:
    """Id da oferta (4º campo do external_reference), se houver."""
    partes = str(ref or "").split("|")
    if len(partes) < 4 or not partes[3]:
        return None
    try:
        return uuid.UUID(partes[3])
    except ValueError:
        return None


async def _oferta_da_referencia(
    db: AsyncSession, ref: object, tenant_id: uuid.UUID
) -> Optional[RetentionOffer]:
    oferta_id = ler_oferta_da_referencia(ref)
    if oferta_id is None:
        return None
    oferta = await db.get(RetentionOffer, oferta_id)
    if oferta is None or oferta.tenant_id != tenant_id:
        return None
    return oferta


def _aceitar_oferta(oferta: RetentionOffer, *, ciclo: str, plano: Optional[Plan],
                    promo: float, cheio: float, preapproval_id: Optional[str] = None) -> None:
    oferta.status = STATUS_ACEITA
    oferta.accepted_at = oferta.accepted_at or datetime.now(timezone.utc)
    oferta.accepted_cycle = ciclo
    oferta.accepted_plan_slug = plano.slug if plano is not None else oferta.accepted_plan_slug
    oferta.promo_amount = Decimal(str(promo))
    oferta.full_amount = Decimal(str(cheio))
    if preapproval_id:
        oferta.preapproval_id = preapproval_id


def ler_referencia(ref: object) -> tuple[Optional[uuid.UUID], Optional[str], Optional[str]]:
    """Lê o external_reference. Aceita o formato antigo (só o id da assinatura)."""
    partes = str(ref or "").split("|")
    try:
        sub_id = uuid.UUID(partes[0])
    except ValueError:
        return None, None, None
    plan_slug = partes[1] if len(partes) > 1 and partes[1] else None
    ciclo = partes[2] if len(partes) > 2 and partes[2] in CICLOS_VALIDOS else None
    return sub_id, plan_slug, ciclo


async def _plano_por_slug(db: AsyncSession, slug: Optional[str]) -> Optional[Plan]:
    if not slug:
        return None
    return (await db.execute(select(Plan).where(Plan.slug == slug))).scalar_one_or_none()


async def _aplicar_uma_vez(db: AsyncSession, chave: str) -> bool:
    """True só na 1ª vez que `chave` aparece (trava no índice único dos eventos).

    O MP manda o mesmo pagamento em dois formatos (`?data.id=&type=` e
    `?id=&topic=`), com ids de notificação diferentes e às vezes no mesmo
    milissegundo. A trava é por recurso + status, então "aprovado" conta uma
    vez e um estorno posterior (outro status) ainda é processado.
    """
    try:
        async with db.begin_nested():
            db.add(BillingWebhookEvent(
                provider="mercadopago", event_id=chave, event_type="aplicado",
                payload={}, processed=True, processed_at=datetime.now(timezone.utc),
            ))
        return True
    except IntegrityError:
        return False


async def _cancelar_recorrencia_antiga(sub: TenantSubscription, nova_id: Optional[str]) -> None:
    """Troca de plano/ciclo pago: para a cobrança do preapproval anterior.

    Sem isso o cliente que passa do mensal para o trimestral (ou troca de
    plano no mensal) continuaria pagando as duas coisas.
    """
    antiga = sub.provider_subscription_id
    if not antiga or antiga == nova_id:
        return
    try:
        await gateway.cancelar_assinatura(antiga)
        logger.info("Recorrência antiga cancelada na troca: sub=%s pre=%s", sub.id, antiga)
    except GatewayPagamentoError as exc:
        # Não trava a ativação do que já foi pago; fica no log para cancelar à mão.
        logger.error("cancelar_recorrencia_antiga_falhou sub=%s pre=%s: %s", sub.id, antiga, exc)


# ─── Subscription endpoints ───────────────────────────────────────────────────

@router.get("/subscription", response_model=SubscriptionOut)
async def get_my_subscription(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SubscriptionOut:
    """Get the current tenant's subscription details."""
    result = await db.execute(
        select(TenantSubscription).where(
            TenantSubscription.tenant_id == current_user.tenant_id
        )
    )
    sub = result.scalar_one_or_none()
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Nenhuma assinatura encontrada para este tenant",
        )
    return await _sub_out_completo(db, sub)


# O antigo POST /subscription (criar/trocar assinatura) foi removido: deixava o
# dono gravar qualquer plan_id e billing_provider na própria assinatura, inclusive
# o Enterprise, que não tem preço e por isso escapava da conferência de valor do
# webhook. Assinatura nova nasce no cadastro; troca de plano é pelo checkout;
# Enterprise é ativado pelo admin (set-plan-by-email).


@router.post("/subscription/cancel", response_model=SubscriptionOut)
async def cancelar_assinatura(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SubscriptionOut:
    """Cancela a assinatura em um clique (Termos, seção 4: sem multa).

    - Para a cobrança: no mensal, cancela o preapproval no Mercado Pago.
    - Período já pago: o acesso continua até current_period_end e depois o
      plano volta para o Gratuito (plan_access.effective_plan_slug).
    - Sem período pago (teste/checkout não concluído): encerra na hora.
    Idempotente: cancelar de novo devolve o mesmo estado.
    """
    if current_user.role.value != "owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Apenas o proprietário do escritório pode cancelar a assinatura",
        )
    sub = (
        await db.execute(
            select(TenantSubscription).where(
                TenantSubscription.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if sub is None or sub.status in ("cancelled", "suspended"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Não há assinatura ativa para cancelar.",
        )
    if sub.cancelled_at is not None:
        return await _sub_out_completo(db, sub)
    if sub.billing_provider == "manual":
        # Contrato Enterprise: prazo e encerramento seguem o contrato assinado.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Seu plano é um contrato com a equipe FiscWise. Para encerrar, fale com "
                "contato@vstack-solutions.com.br."
            ),
        )

    # Para a cobrança recorrente ANTES de gravar: se o gateway falhar, nada muda
    # aqui e o cliente pode tentar de novo (nunca "cancelado" com cartão cobrando).
    if sub.provider_subscription_id and sub.billing_provider == "mercadopago":
        try:
            await gateway.cancelar_assinatura(sub.provider_subscription_id)
        except GatewayNaoConfiguradoError as exc:
            logger.error("cancelamento_sem_gateway sub=%s: %s", sub.id, exc)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=_COBRANCA_INDISPONIVEL
            ) from exc
        except GatewayPagamentoError as exc:
            logger.warning("cancelamento_mp_falhou sub=%s: %s", sub.id, exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Não foi possível cancelar no Mercado Pago agora. Tente de novo em instantes.",
            ) from exc

    agora = datetime.now(timezone.utc)
    sub.cancelled_at = agora
    if _troca_e_so_do_valor_mensal(sub):
        # A recorrência acabou de ser cancelada: não há próxima cobrança para trocar.
        limpar_troca(sub)
    fim = _aware(sub.current_period_end)
    if sub.status != "active" or fim is None or fim <= agora:
        # Nada pago em vigor: encerra já.
        sub.status = "cancelled"
        tenant = (
            await db.execute(select(Tenant).where(Tenant.id == sub.tenant_id))
        ).scalar_one_or_none()
        if tenant is not None:
            tenant.subscription_status = SubscriptionStatus.CANCELLED
    await db.commit()
    await db.refresh(sub)
    logger.info("Assinatura cancelada pelo dono: tenant=%s ate=%s", sub.tenant_id, fim)
    return await _sub_out_completo(db, sub)


# ─── Troca para um plano mais barato (vale no fim do período pago) ─────────────

class TrocaPlanoRequest(BaseModel):
    plan_slug: str


def _exigir_dono(current_user: User, acao: str) -> None:
    if current_user.role.value != "owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Apenas o proprietário do escritório pode {acao}.",
        )


async def _assinatura_do_escritorio(db: AsyncSession, tenant_id: uuid.UUID) -> Optional[TenantSubscription]:
    return (
        await db.execute(select(TenantSubscription).where(TenantSubscription.tenant_id == tenant_id))
    ).scalar_one_or_none()


def _erro_gateway(exc: Exception, contexto: str, sub_id: object) -> HTTPException:
    if isinstance(exc, GatewayNaoConfiguradoError):
        logger.error("%s_sem_gateway sub=%s: %s", contexto, sub_id, exc)
        return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=_COBRANCA_INDISPONIVEL)
    logger.warning("%s_mp_falhou sub=%s: %s", contexto, sub_id, exc)
    return HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail="Não foi possível falar com o Mercado Pago agora. Tente de novo em instantes.",
    )


@router.post("/subscription/troca", response_model=SubscriptionOut)
async def agendar_troca_de_plano(
    body: TrocaPlanoRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SubscriptionOut:
    """Agenda a troca do mensal para um plano mais barato.

    Vale no fim do período já pago: até lá o escritório segue no plano atual.
    A mesma recorrência do Mercado Pago passa a cobrar o valor do plano novo
    na próxima cobrança (sem novo cartão e sem cobrança agora). Subir de plano
    não passa aqui: é pelo checkout, e vale na hora.
    """
    _exigir_dono(current_user, "trocar o plano")
    if not settings.PAGAMENTOS_GO_LIVE:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Pagamentos em configuração — cobrança ainda não habilitada.",
        )
    sub = await _assinatura_do_escritorio(db, current_user.tenant_id)
    if sub is not None and sub.billing_provider == "manual":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Seu plano é um contrato com a equipe FiscWise. Para mudar, fale com "
                "contato@vstack-solutions.com.br."
            ),
        )
    if (
        sub is None or not periodo_pago_em_curso(sub) or sub.cancelled_at is not None
        or sub.billing_cycle != "mensal" or not sub.provider_subscription_id
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A troca agendada vale para a assinatura mensal ativa. Escolha o plano e pague pelo checkout.",
        )
    atual = await db.get(Plan, sub.plan_id)
    alvo = await _plano_por_slug(db, body.plan_slug)
    if not _plano_pago_ativo(alvo):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Plano indisponível para assinatura")
    if not eh_downgrade(atual, alvo):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Para subir de plano, use o checkout: o plano novo vale assim que o pagamento é aprovado.",
        )
    try:
        await gateway.atualizar_valor_assinatura(sub.provider_subscription_id, alvo.price_monthly)
    except (GatewayNaoConfiguradoError, GatewayPagamentoError) as exc:
        raise _erro_gateway(exc, "troca_agendada", sub.id) from exc

    sub.pending_plan_id = alvo.id
    sub.pending_billing_cycle = "mensal"
    sub.pending_change_at = sub.current_period_end
    await db.commit()
    await db.refresh(sub)
    logger.info("Troca de plano agendada: tenant=%s para=%s em=%s",
                current_user.tenant_id, alvo.slug, sub.pending_change_at)
    return await _sub_out_completo(db, sub)


@router.delete("/subscription/troca", response_model=SubscriptionOut)
async def desfazer_troca_de_plano(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SubscriptionOut:
    """Desfaz a troca agendada no mensal: a recorrência volta ao valor do plano atual."""
    _exigir_dono(current_user, "trocar o plano")
    sub = await _assinatura_do_escritorio(db, current_user.tenant_id)
    if sub is None or sub.pending_plan_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Não há troca de plano agendada.")
    if not _troca_e_so_do_valor_mensal(sub):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Este plano já foi pago e começa no fim do período atual. Para desfazer, fale com "
                "contato@vstack-solutions.com.br."
            ),
        )
    try:
        await gateway.atualizar_valor_assinatura(sub.provider_subscription_id, sub.amount)
    except (GatewayNaoConfiguradoError, GatewayPagamentoError) as exc:
        raise _erro_gateway(exc, "desfazer_troca", sub.id) from exc
    limpar_troca(sub)
    await db.commit()
    await db.refresh(sub)
    logger.info("Troca de plano desfeita: tenant=%s", current_user.tenant_id)
    return await _sub_out_completo(db, sub)


# ─── Mercado Pago: config + checkout + webhook ────────────────────────────────

class CheckoutRequest(BaseModel):
    plan_slug: str
    ciclo: str = "mensal"          # mensal | trimestral | semestral | anual
    metodo: str = "cartao"         # pix | cartao (ignorado no mensal, que é recorrente no cartão)
    # Oferta de reconquista: o servidor confere se há oferta vigente e calcula o preço.
    oferta: bool = False


class OfertaPlanoOut(BaseModel):
    plan_slug: str
    plan_name: str
    mensal_promo: float
    mensal_cheio: float
    mensal_desconto_pct: int
    anual_promo: float
    anual_cheio: float
    anual_desconto_pct: int
    anual_max_parcelas: int
    anual_parcela: float


class OfertaOut(BaseModel):
    ativa: bool
    expires_at: Optional[str] = None
    planos: list[OfertaPlanoOut] = []


class CheckoutResponse(BaseModel):
    tipo: str
    id: Optional[str]
    init_point: Optional[str]


class PagamentoConfigResponse(BaseModel):
    gateway: str = "mercadopago"
    public_key: str
    go_live: bool


@router.get("/oferta", response_model=OfertaOut)
async def oferta_atual(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> OfertaOut:
    """Oferta de reconquista vigente do escritório (só o dono vê)."""
    if current_user.role.value != "owner":
        return OfertaOut(ativa=False)
    oferta = await oferta_vigente(db, current_user.tenant_id)
    if oferta is None:
        return OfertaOut(ativa=False)
    planos = await planos_da_oferta(db)
    return OfertaOut(
        ativa=True,
        expires_at=_fmt(_aware(oferta.expires_at)),
        planos=[OfertaPlanoOut(**p) for p in precos_da_oferta(planos)],
    )


@router.get("/config", response_model=PagamentoConfigResponse)
async def billing_config(current_user: User = Depends(get_current_user)) -> PagamentoConfigResponse:
    """Dados públicos do gateway para o frontend (public key é seguro expor)."""
    return PagamentoConfigResponse(
        public_key=settings.MERCADO_PAGO_PUBLIC_KEY,
        go_live=settings.PAGAMENTOS_GO_LIVE,
    )


@router.post("/checkout", response_model=CheckoutResponse, status_code=status.HTTP_201_CREATED)
async def criar_checkout(
    body: CheckoutRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CheckoutResponse:
    """Cria a assinatura mensal (preapproval) no Mercado Pago e devolve o init_point.

    Owner only · rejeita dados de cartão (sempre 400) · 503 enquanto
    PAGAMENTOS_GO_LIVE desligado · valor calculado no servidor a partir do Plan.
    """
    # Rejeita PAN/CVV ANTES do gate de go-live (sempre 400).
    try:
        raw = await request.json()
    except Exception:
        raw = {}
    if isinstance(raw, dict) and any(str(k).lower() in _CAMPOS_CARTAO for k in raw):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Dados de cartão não são aceitos aqui (use o checkout do Mercado Pago).",
        )

    if current_user.role.value != "owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Apenas o proprietário pode assinar",
        )
    if not settings.PAGAMENTOS_GO_LIVE:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Pagamentos em configuração — cobrança ainda não habilitada.",
        )

    if body.ciclo not in CICLOS_VALIDOS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Ciclo inválido: {body.ciclo}")
    if body.metodo not in ("pix", "cartao"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Método inválido: {body.metodo}")

    plan = (
        await db.execute(select(Plan).where(Plan.slug == body.plan_slug))
    ).scalar_one_or_none()
    # PLA-01: só plano ativo e pago (o Gratuito antigo, os anuais legados e o
    # Enterprise, que é por contrato, ficam fora do checkout).
    if not _plano_pago_ativo(plan):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Plano indisponível para assinatura")

    sub = (
        await db.execute(
            select(TenantSubscription).where(
                TenantSubscription.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if sub is None:
        sub = TenantSubscription(
            tenant_id=current_user.tenant_id, plan_id=plan.id,
            status="trialing", currency="BRL", billing_provider="mercadopago",
            amount=plan.price_monthly, billing_cycle=body.ciclo,
        )
        db.add(sub)
        await db.flush()
    if sub.billing_provider == "manual" and sub.status == "active":
        # Contrato (Enterprise ou conta liberada pela equipe): o aviso do gateway
        # nunca muda um contrato manual, então o pagamento ficaria sem efeito.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Seu plano é um contrato com a equipe FiscWise. Para mudar, fale com "
                "contato@vstack-solutions.com.br."
            ),
        )
    plano_atual = await db.get(Plan, sub.plan_id) if periodo_pago_em_curso(sub) else None
    if body.ciclo == "mensal" and eh_downgrade(plano_atual, plan) and not body.oferta:
        # Descer de plano vale no fim do período pago. No mensal, a troca é feita
        # na própria recorrência (POST /billing/subscription/troca); de um
        # pré-pago, o mensal só começa quando o período acabar.
        mensal_atual = sub.billing_cycle == "mensal" and bool(sub.provider_subscription_id)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Para ir a um plano mais barato no mensal, agende a troca: ela vale no fim do período pago."
                if mensal_atual else
                "Seu plano atual está pago até o fim do período. Para o mensal de um plano mais barato, "
                "assine perto do fim; ou escolha trimestral, semestral ou anual, que começam quando o "
                "período atual acabar."
            ),
            headers={"X-Error-Code": "TROCA_AGENDADA" if mensal_atual else "PERIODO_PREPAGO_EM_CURSO"},
        )
    # A linha da assinatura guarda o que está PAGO. Abrir um checkout não muda
    # plano, ciclo, valor nem o id da recorrência: o pedido viaja no
    # external_reference e só vale quando o webhook confirmar o pagamento.
    # (Antes, abrir o mensal e depois o trimestral deixava ciclo=trimestral com
    # o id do preapproval antigo, mesmo sem pagar nada.)
    oferta = None
    if body.oferta:
        # Preço da oferta SEMPRE calculado aqui; o cliente só diz que quer a oferta.
        if body.ciclo not in ("mensal", "anual"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A oferta vale só para o plano mensal no cartão ou para o anual.",
            )
        oferta = await oferta_vigente(db, current_user.tenant_id)
        if oferta is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Esta oferta não está mais disponível. Os planos seguem com o preço normal.",
                headers={"X-Error-Code": "OFERTA_INDISPONIVEL"},
            )
    referencia = montar_referencia(sub.id, plan.slug, body.ciclo, oferta.id if oferta else None)

    try:
        if body.ciclo == "mensal":
            # Assinatura recorrente no cartão (preapproval). Na oferta, o 1º mês
            # sai com desconto e o webhook volta o valor ao cheio (PUT).
            precos = preco_oferta(plan.price_monthly) if oferta else None
            resultado = await gateway.criar_assinatura(
                plano_nome=plan.name,
                preco_mensal=precos["mensal_promo"] if precos else plan.price_monthly,
                email_pagador=current_user.email, referencia=referencia,
                reason=reason_oferta_mensal(plan.name, plan.price_monthly) if oferta else None,
            )
        elif oferta is not None:
            # Anual da oferta: 25% no total, Pix ou cartão em até 6x; o link vence com a oferta.
            precos = preco_oferta(plan.price_monthly)
            resultado = await gateway.criar_cobranca_unica(
                plano_nome=plan.name, preco_mensal=plan.price_monthly,
                ciclo=body.ciclo, metodo=body.metodo,
                email_pagador=current_user.email, referencia=referencia,
                valor_oferta=precos["anual_promo"],
                max_parcelas_oferta=precos["anual_max_parcelas"],
                expira_em=_aware(oferta.expires_at),
            )
        else:
            # Ciclo pré-pago: checkout único (Pix -15% ou cartão até 6x sem juros).
            resultado = await gateway.criar_cobranca_unica(
                plano_nome=plan.name, preco_mensal=plan.price_monthly,
                ciclo=body.ciclo, metodo=body.metodo,
                email_pagador=current_user.email, referencia=referencia,
            )
    except GatewayNaoConfiguradoError as exc:
        logger.error("checkout_sem_gateway tenant=%s: %s", current_user.tenant_id, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=_COBRANCA_INDISPONIVEL
        ) from exc
    except GatewayPagamentoError as exc:
        logger.warning("checkout_mp_falhou tenant=%s: %s", current_user.tenant_id, exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Não foi possível falar com o Mercado Pago agora. Tente de novo em instantes.",
        ) from exc

    await db.commit()
    logger.info(
        "Checkout MP criado: tenant=%s plano=%s ciclo=%s metodo=%s",
        current_user.tenant_id, plan.slug, body.ciclo, body.metodo,
    )
    return CheckoutResponse(**resultado)


@router.post("/webhook/mercadopago", status_code=status.HTTP_200_OK)
async def mercadopago_webhook(
    request: Request,
    x_signature: Optional[str] = Header(default=None, alias="x-signature"),
    x_request_id: Optional[str] = Header(default=None, alias="x-request-id"),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Webhook do Mercado Pago — HMAC-validado, idempotente, reconcilia no gateway.

    NUNCA confia no corpo: consulta o gateway, casa pela assinatura local
    (provider_subscription_id) e só ativa se autorizado E valor conferido.
    Cancelamento/pausa do preapproval → suspende o acesso (proteção de receita).
    """
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}

    qp = request.query_params
    tipo = (body.get("type") or body.get("topic") or qp.get("type") or qp.get("topic") or "").lower()
    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    # O MP assina o `data.id` da query string; o corpo é só reserva.
    id_query = qp.get("data.id") or qp.get("id")
    recurso_id = str(id_query or data.get("id") or body.get("id") or "")

    if not validar_assinatura_webhook(
        x_signature=x_signature, x_request_id=x_request_id,
        data_id=recurso_id, max_idade_segundos=600,
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Assinatura inválida")

    if not recurso_id:
        return {"status": "ignorado"}

    # Idempotência: dedup pela notificação (id do corpo, senão x-request-id).
    event_id = str(body.get("id") or x_request_id or f"{tipo}:{recurso_id}")
    evento = BillingWebhookEvent(
        provider="mercadopago", event_id=event_id,
        event_type=tipo or "desconhecido", payload=body,
    )
    db.add(evento)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        return {"status": "already_processed"}

    processadores = {
        "preapproval": _processar_preapproval,
        "subscription_preapproval": _processar_preapproval,
        "subscription_authorized_payment": _processar_cobranca_mensal,
        "payment": _processar_pagamento_avulso,
    }
    processar = processadores.get(tipo) if gateway.configurado() else None
    if processar is not None:
        try:
            await processar(db, recurso_id, event_id)
        except _RevisaoManual as exc:
            # Nada aplicado; o motivo fica no evento para a equipe conferir.
            logger.warning("webhook_revisao_manual evento=%s: %s", event_id, exc)
            evento.error_message = f"Para revisão manual: {exc}"
        except GatewayPagamentoError as exc:
            if exc.status_code == 404 and body.get("live_mode") is False:
                # Simulação do painel com id inventado (ex.: "123456"): o recurso
                # não existe e nunca vai existir. Com 503 o MP repetiria à toa.
                # Notificação real (live_mode true) com 404 continua no 503
                # abaixo, para o MP tentar de novo.
                await db.rollback()
                db.add(BillingWebhookEvent(
                    provider="mercadopago", event_id=event_id,
                    event_type=tipo or "desconhecido", payload=body,
                    error_message=f"Recurso inexistente no Mercado Pago (teste): {exc}",
                ))
                await db.commit()
                return {"status": "ignorado"}
            logger.warning("webhook_reconciliacao_falhou: %s", exc)
            # Não grava o evento: com 503 o Mercado Pago reenvia e a
            # reconciliação roda de novo (antes o retry caía em already_processed
            # e o pagamento nunca ativava o plano).
            await db.rollback()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Reconciliação indisponível, tente novamente",
            )
        evento.processed = True
        evento.processed_at = datetime.now(timezone.utc)

    await db.commit()
    return {"status": "ok"}


async def _processar_preapproval(db: AsyncSession, recurso_id: str, event_id: str) -> None:
    """Assinatura mensal (preapproval).

    Autorizada: confere plano, moeda e valor e LIGA a recorrência à assinatura
    (id, plano, valor), mas não ativa nada. SEC-M3: o acesso só é liberado ou
    estendido pela cobrança aprovada (subscription_authorized_payment).
    Cancelada/pausada: suspende (proteção de receita).
    """
    pre = await gateway.obter_preapproval(recurso_id)
    pre_status = (pre.get("status") or "").lower()
    recorrente = pre.get("auto_recurring") or {}
    valor_mensal = _centavos(recorrente.get("transaction_amount"))
    sub_ref, plano_ref, _ = ler_referencia(pre.get("external_reference"))
    sub = (
        await db.execute(
            select(TenantSubscription).where(TenantSubscription.provider_subscription_id == recurso_id)
        )
    ).scalar_one_or_none()
    if sub is None and sub_ref is not None:
        # 1ª autorização: o checkout não grava mais o id do preapproval.
        sub = (
            await db.execute(select(TenantSubscription).where(TenantSubscription.id == sub_ref))
        ).scalar_one_or_none()
    if sub is None:
        return

    agora = datetime.now(timezone.utc)
    eh_a_atual = sub.provider_subscription_id == recurso_id

    if pre_status == "authorized":
        if sub.billing_provider == "manual":
            raise _RevisaoManual(f"assinatura {sub.id} é contrato manual; recorrência {recurso_id} não aplicada")
        if eh_a_atual and _troca_e_so_do_valor_mensal(sub):
            # Aviso do PUT da troca agendada: a recorrência já cobra o valor do
            # plano novo, que só vale na próxima cobrança. Nada a mudar agora.
            plano_novo = await db.get(Plan, sub.pending_plan_id)
            if plano_novo is not None and valor_mensal == valor_centavos(plano_novo.price_monthly):
                sub.last_event_id = event_id
                sub.last_event_at = agora
                return
        plano = await _plano_por_slug(db, plano_ref)
        if plano_ref and not _plano_pago_ativo(plano):
            raise _RevisaoManual(f"plano '{plano_ref}' inativo ou sem preço (sub {sub.id})")
        if not _moeda_ok(recorrente):
            raise _RevisaoManual(f"moeda '{recorrente.get('currency_id')}' na recorrência {recurso_id}")
        preco = plano.price_monthly if plano is not None else sub.amount
        if valor_mensal <= 0 or preco is None:
            raise _RevisaoManual(f"valor ausente na recorrência {recurso_id} (sub {sub.id})")
        sub.last_event_id = event_id
        sub.last_event_at = agora
        if valor_mensal != valor_centavos(preco):
            # Valor promocional só vale com a oferta de reconquista da referência
            # (do mesmo escritório, ainda vigente e não usada por outra assinatura).
            oferta = await _oferta_da_referencia(db, pre.get("external_reference"), sub.tenant_id)
            precos = preco_oferta(preco)
            oferta_ok = (
                _oferta_valida(oferta, _data_gateway(pre, "date_created"), recurso_id)
                and valor_mensal == _centavos(precos["mensal_promo"])
            )
            if not oferta_ok:
                logger.warning(
                    "webhook_valor_divergente sub=%s esperado=%s pago=%s",
                    sub.id, valor_centavos(preco), valor_mensal,
                )
                raise _RevisaoManual(
                    f"valor divergente na recorrência {recurso_id}: esperado "
                    f"{valor_centavos(preco)} centavos, autorizado {valor_mensal}"
                )
            _aceitar_oferta(
                oferta, ciclo="mensal", plano=plano, promo=precos["mensal_promo"],
                cheio=precos["mensal_cheio"], preapproval_id=recurso_id,
            )
        if not eh_a_atual:
            # Nova recorrência (1ª assinatura ou troca de plano/ciclo): para a
            # antiga e liga esta. O plano do escritório só muda com o pagamento.
            await _cancelar_recorrencia_antiga(sub, recurso_id)
            sub.provider_subscription_id = recurso_id
            sub.billing_provider = "mercadopago"
            sub.billing_cycle = "mensal"
            sub.cancelled_at = None
            limpar_troca(sub)
            if plano is not None:
                sub.plan_id = plano.id
                sub.amount = plano.price_monthly
    elif pre_status in ("cancelled", "paused"):
        if not eh_a_atual:
            # Aviso de uma recorrência que já foi trocada (ou nunca foi paga):
            # não mexe na assinatura que está valendo.
            return
        sub.last_event_id = event_id
        sub.last_event_at = agora
        fim = _aware(sub.current_period_end)
        if (
            pre_status == "cancelled" and sub.cancelled_at is not None
            and sub.status == "active" and fim is not None and fim > agora
        ):
            # Cancelamento pedido pelo dono: o período pago segue até o fim.
            pass
        elif sub.status in ("active", "trialing", "past_due"):
            sub.status = "suspended"
            if pre_status == "cancelled":
                sub.cancelled_at = agora


async def _assinatura_da_recorrencia(db: AsyncSession, pre_id: str) -> Optional[TenantSubscription]:
    return (
        await db.execute(
            select(TenantSubscription).where(TenantSubscription.provider_subscription_id == pre_id)
        )
    ).scalar_one_or_none()


async def _processar_cobranca_mensal(db: AsyncSession, recurso_id: str, event_id: str) -> None:
    """Cobrança mensal da assinatura (todo mês, inclusive a 1ª).

    SEC-M3: só a cobrança APROVADA, em real e com o valor certo ativa e
    estende o período (hoje + 30 dias). Cobrança recusada no fim do período
    vira past_due; o acesso continua até o fim do período mais a tolerância
    de plan_access (TOLERANCIA_MENSAL_DIAS), enquanto o Mercado Pago tenta de novo.
    """
    aut = await gateway.obter_pagamento_autorizado(recurso_id)
    pre_id = str(aut.get("preapproval_id") or "")
    pagamento = aut.get("payment") if isinstance(aut.get("payment"), dict) else {}
    pag_status = (pagamento.get("status") or "").lower()
    if not pre_id:
        return
    sub = await _assinatura_da_recorrencia(db, pre_id)
    if sub is None:
        # A cobrança chegou antes do aviso da autorização: liga a recorrência
        # agora (mesmas conferências do preapproval) e segue.
        await _processar_preapproval(db, pre_id, event_id)
        await db.flush()
        sub = await _assinatura_da_recorrencia(db, pre_id)
    if sub is None:
        return
    agora = datetime.now(timezone.utc)
    sub.last_event_id = event_id
    sub.last_event_at = agora

    if pag_status != "approved":
        fim = _aware(sub.current_period_end)
        recusada = pag_status in ("rejected", "cancelled") or (aut.get("status") or "").lower() == "recycling"
        # Só no fim do período: um aviso velho de tentativa recusada que chega
        # depois de uma cobrança aprovada (período já estendido) não rebaixa.
        if recusada and sub.status == "active" and fim is not None and fim <= agora + timedelta(days=2):
            sub.status = "past_due"
            logger.warning("cobranca_mensal_recusada sub=%s pre=%s", sub.id, pre_id)
        return

    pago_cent = _centavos(aut.get("transaction_amount"))
    if not _moeda_ok(aut) or pago_cent <= 0 or sub.amount is None:
        raise _RevisaoManual(
            f"cobrança {recurso_id} com moeda '{aut.get('currency_id')}' ou valor {pago_cent} inválido"
        )
    oferta = None
    troca_nesta_cobranca = False
    if _troca_e_so_do_valor_mensal(sub) and pago_cent != valor_centavos(sub.amount):
        plano_novo = await db.get(Plan, sub.pending_plan_id)
        troca_nesta_cobranca = (
            plano_novo is not None and pago_cent == valor_centavos(plano_novo.price_monthly)
        )
    if pago_cent != valor_centavos(sub.amount) and not troca_nesta_cobranca:
        # Oferta de reconquista: a cobrança com o valor promo desta assinatura vale.
        oferta = (
            await db.execute(select(RetentionOffer).where(RetentionOffer.preapproval_id == pre_id))
        ).scalar_one_or_none()
        if oferta is None or oferta.promo_amount is None or pago_cent != valor_centavos(oferta.promo_amount):
            logger.warning(
                "webhook_valor_divergente sub=%s esperado=%s pago=%s",
                sub.id, valor_centavos(sub.amount), pago_cent,
            )
            raise _RevisaoManual(
                f"valor divergente na cobrança {recurso_id}: esperado "
                f"{valor_centavos(sub.amount)} centavos, pago {pago_cent}"
            )
    if sub.status in ("cancelled", "suspended") and sub.cancelled_at is not None:
        # Recorrência encerrada (pelo dono ou pelo gateway): cobrança atrasada dela
        # não reativa. Assinar de novo liga uma recorrência nova, que zera
        # cancelled_at, e aí a cobrança aprovada ativa normalmente.
        return
    if not await _aplicar_uma_vez(db, f"aplicado:authorized_payment:{recurso_id}:aprovado"):
        return
    if troca_nesta_cobranca:
        # 1ª cobrança com o valor do plano mais barato: a troca agendada vale agora.
        await aplicar_troca(db, sub)
    if oferta is not None:
        if oferta.promo_charged_at is not None:
            # 2ª cobrança ainda com desconto: o PUT falhou antes. O cliente pagou,
            # então vale; tenta o reajuste de novo.
            logger.error(
                "oferta_cobranca_promo_repetida tenant=%s pre=%s — reaplicando o preço cheio",
                sub.tenant_id, pre_id,
            )
        else:
            oferta.promo_charged_at = agora
        oferta.price_bumped_at = None
        await reajustar_para_preco_cheio(db, oferta)
    # max(): dois avisos da mesma época não viram 60 dias.
    fim_atual = _aware(sub.current_period_end)
    novo_fim = agora + timedelta(days=30)
    if fim_atual is None or fim_atual < novo_fim:
        sub.current_period_start = agora
        sub.current_period_end = novo_fim
    sub.status = "active"
    await _refletir_plano_no_tenant(db, sub)


async def _processar_pagamento_avulso(db: AsyncSession, recurso_id: str, event_id: str) -> None:
    """Ciclos pré-pagos (trimestral/semestral/anual): pagamento único.

    Reconcilia no gateway; casa pelo external_reference e só ativa se aprovado
    E valor == Pix ou cartão esperado para o plano e o ciclo pedidos.
    """
    pag = await gateway.obter_pagamento(recurso_id)
    pag_status = (pag.get("status") or "").lower()
    sub_id, plano_ref, ciclo_ref = ler_referencia(pag.get("external_reference"))
    if sub_id is None:
        return
    sub = (
        await db.execute(select(TenantSubscription).where(TenantSubscription.id == sub_id))
    ).scalar_one_or_none()
    if sub is None:
        return
    agora = datetime.now(timezone.utc)
    sub.last_event_id = event_id
    sub.last_event_at = agora

    if pag_status == "approved":
        if sub.billing_provider == "manual":
            raise _RevisaoManual(f"assinatura {sub.id} é contrato manual; pagamento {recurso_id} não aplicado")
        plano = await _plano_por_slug(db, plano_ref)
        if plano_ref and not _plano_pago_ativo(plano):
            raise _RevisaoManual(f"plano '{plano_ref}' inativo ou sem preço (sub {sub.id}, pagamento {recurso_id})")
        preco = plano.price_monthly if plano is not None else sub.amount
        ciclo = ciclo_ref or sub.billing_cycle
        pago_cent = _centavos(pag.get("transaction_amount"))
        if not _moeda_ok(pag) or pago_cent <= 0 or preco is None:
            raise _RevisaoManual(
                f"pagamento {recurso_id} com moeda '{pag.get('currency_id')}' ou valor {pago_cent} inválido"
            )
        aceitos_cent = {_centavos(v) for v in valores_aceitos(preco, ciclo)}
        oferta = None
        if pago_cent not in aceitos_cent and ciclo == "anual":
            # Anual da oferta de reconquista (25% no total), só se ainda vigente.
            oferta = await _oferta_da_referencia(db, pag.get("external_reference"), sub.tenant_id)
            precos = preco_oferta(preco)
            momento = _data_gateway(pag, "date_approved", "date_created")
            if (
                oferta is not None and oferta.accepted_at is None
                and _oferta_valida(oferta, momento)
                and pago_cent == _centavos(precos["anual_promo"])
            ):
                aceitos_cent.add(pago_cent)
            else:
                oferta = None
        if pago_cent not in aceitos_cent:
            logger.warning(
                "webhook_valor_divergente sub=%s ciclo=%s aceitos=%s pago=%s",
                sub.id, ciclo, aceitos_cent, pago_cent,
            )
            raise _RevisaoManual(
                f"valor divergente no pagamento {recurso_id} ({ciclo}): pago {pago_cent} centavos"
            )
        if not await _aplicar_uma_vez(db, f"aplicado:payment:{recurso_id}:aprovado"):
            return  # mesmo pagamento, outro formato de aviso: já aplicado
        if oferta is not None:
            precos = preco_oferta(preco or 0)
            _aceitar_oferta(oferta, ciclo="anual", plano=plano,
                            promo=precos["anual_promo"], cheio=precos["anual_cheio"])
        ciclo_info = get_ciclo(ciclo) or {"meses": 1}
        dias_pagos = timedelta(days=30 * int(ciclo_info["meses"]))
        plano_atual = await db.get(Plan, sub.plan_id) if periodo_pago_em_curso(sub, agora) else None
        agendar = plano is not None and eh_downgrade(plano_atual, plano)
        # Pré-pago confirmado: o mensal anterior (se houver) para de cobrar.
        await _cancelar_recorrencia_antiga(sub, None)
        sub.provider_subscription_id = None
        sub.billing_provider = "mercadopago"
        sub.billing_cycle = ciclo
        sub.status = "active"
        sub.cancelled_at = None
        if agendar:
            # Plano mais barato pago enquanto o atual ainda vale: começa quando o
            # período pago acabar (nada se perde) e emenda o período novo nele.
            fim_atual = _aware(sub.current_period_end)
            sub.pending_plan_id = plano.id
            sub.pending_billing_cycle = ciclo
            sub.pending_change_at = fim_atual
            sub.current_period_end = fim_atual + dias_pagos
            logger.info("Troca de plano paga e agendada: sub=%s para=%s em=%s", sub.id, plano.slug, fim_atual)
            return
        limpar_troca(sub)
        if plano is not None:
            sub.plan_id = plano.id
            sub.amount = plano.price_monthly
        sub.current_period_start = agora
        sub.current_period_end = agora + dias_pagos
        await _refletir_plano_no_tenant(db, sub)
    elif pag_status in ("refunded", "charged_back"):
        # Estorno/chargeback → suspende (proteção de receita). Contrato manual
        # (Enterprise) não é derrubado por aviso de um pagamento antigo.
        if sub.billing_provider == "manual":
            logger.warning("estorno_ignorado_contrato_manual sub=%s pagamento=%s", sub.id, recurso_id)
        elif sub.status in ("active", "trialing", "past_due"):
            sub.status = "suspended"
