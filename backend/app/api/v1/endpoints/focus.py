"""Daily focus aggregator.

Builds the "what needs your attention today" list from real sources:
pending deadline items, unread fiscal mailbox messages, unpaid tax guides,
expiring digital certificates and pending client documents. Read-only —
no new tables.

A ordem é regra fixa e auditável, não IA (FOC-01 e PRI-01): dentro de cada
grupo, a maior pontuação primeiro (prazo + multa estimada + atrasos do
cliente, ver ``app.domain.obligations.prioridade``), depois o prazo mais
próximo e, por fim, o nome do cliente. Cada item traz os motivos da
pontuação. Certificado que vence em até 15 dias é crítico; de 16 a 30 dias
fica na semana (CER-01).
"""

import uuid
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, get_db
from app.models.user import User
from app.models.operations import (
    AccountingClient,
    ClientDocument,
    ClientPortalInvite,
    DeadlineItem,
    DigitalCertificate,
)
from app.domain.fiscal_mailbox.models import FiscalMailboxMessage
from app.domain.guias.models import TaxGuide
from app.domain.obligations.prioridade import codigo_pelo_titulo, pontuar, regras_publicas
from app.models.obligation import ObligationInstance, ObligationRule

router = APIRouter(prefix="/focus", tags=["Daily Focus"])

_SOURCE_LIMIT = 20

# Certificados: até 15 dias é crítico; de 16 a 30 dias, atenção na semana.
CERT_CRITICAL_DAYS = 15
CERT_WARNING_DAYS = 30

_RISK_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}


_OPEN_INSTANCE_STATUSES = ("pending", "in_progress", "overdue")
_PAID_GUIDE_STATUSES = ("paga", "paid", "cancelada")


def _sort_key(item: Dict[str, Any]) -> tuple:
    """Pontuação (maior primeiro), depois prazo (sem prazo no fim), depois cliente.

    Sem pontuação, cai no risco, como era antes do PRI-01.
    """
    if "score" in item:
        primeiro: Any = -int(item["score"])
    else:
        primeiro = _RISK_RANK.get(item.get("risk") or "", len(_RISK_RANK))
    return (
        primeiro,
        item.get("deadline") or "9999-12-31",
        (item.get("client") or "").casefold(),
    )


def sort_focus_items(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Ordena dentro de cada grupo sem mudar a ordem dos grupos na resposta."""
    return sorted(items, key=_sort_key)


def _cert_bucket(days_left: int) -> tuple[str, str]:
    """(grupo, risco) de um certificado pelo número de dias até vencer."""
    if days_left <= CERT_CRITICAL_DAYS:
        return "critical", "critical"
    return "week", "medium"


def _item(
    *,
    id: str,
    group: str,
    type: str,
    title: str,
    client: str,
    competence: str | None,
    deadline: str | None,
    risk: str,
    status: str,
    primary_label: str,
    primary_href: str,
    secondary_label: str | None = None,
    secondary_href: str | None = None,
    responsible: str = "Você",
    client_id: Optional[uuid.UUID] = None,
    due: Optional[date] = None,
    code: Optional[str] = None,
    amount: Optional[Decimal] = None,
    severity: Optional[str] = None,
) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "id": id,
        "group": group,
        "type": type,
        "title": title,
        "client": client,
        "competence": competence,
        "deadline": deadline,
        "risk": risk,
        "status": status,
        "responsible": responsible,
        "primary_action": {"label": primary_label, "href": primary_href},
    }
    if secondary_label and secondary_href:
        item["secondary_action"] = {"label": secondary_label, "href": secondary_href}
    # Dados só para pontuar (PRI-01); saem da resposta em _score_items.
    item["_meta"] = {
        "client_id": client_id,
        "due": due,
        "code": code,
        "amount": amount,
        "severity": severity,
    }
    return item


async def _overdue_by_client(db: AsyncSession, tenant_id: uuid.UUID, today: date) -> Counter:
    """Itens em atraso por cliente: tarefas, obrigações e guias (risco do cliente)."""
    counts: Counter = Counter()
    queries = [
        select(DeadlineItem.client_id, func.count())
        .where(
            DeadlineItem.tenant_id == tenant_id,
            DeadlineItem.status == "pending",
            DeadlineItem.due_date < today,
        )
        .group_by(DeadlineItem.client_id),
        select(ObligationInstance.client_id, func.count())
        .where(
            ObligationInstance.tenant_id == tenant_id,
            ObligationInstance.status.in_(_OPEN_INSTANCE_STATUSES),
            ObligationInstance.due_date < today,
        )
        .group_by(ObligationInstance.client_id),
        select(TaxGuide.client_id, func.count())
        .where(
            TaxGuide.tenant_id == tenant_id,
            TaxGuide.status.notin_(_PAID_GUIDE_STATUSES),
            TaxGuide.vencimento < today,
            TaxGuide.client_id.is_not(None),
        )
        .group_by(TaxGuide.client_id),
    ]
    for query in queries:
        for client_id, total in (await db.execute(query)).all():
            counts[client_id] += int(total)
    return counts


def _score_items(items: List[Dict[str, Any]], overdue: Counter, today: date) -> List[Dict[str, Any]]:
    """Pontua cada item pela regra fixa (PRI-01) e tira os dados internos."""
    for item in items:
        meta = item.pop("_meta", {})
        client_id = meta.get("client_id")
        due = meta.get("due")
        others = overdue.get(client_id, 0) if client_id else 0
        if others and due is not None and due < today and item["type"] in ("obligation", "guide"):
            others -= 1  # o próprio item já conta no prazo
        item.update(
            pontuar(
                prazo=due,
                hoje=today,
                codigo=meta.get("code"),
                valor=meta.get("amount"),
                gravidade_mensagem=meta.get("severity"),
                atrasos_do_cliente=max(others, 0),
            )
        )
    return items


@router.get("")
async def get_focus_items(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    tenant_id: uuid.UUID = current_user.tenant_id
    today = date.today()
    week_limit = today + timedelta(days=7)
    cert_limit = today + timedelta(days=CERT_WARNING_DAYS)
    items: List[Dict[str, Any]] = []

    # 1. Pending deadline items (overdue -> critical, today -> today, next 7d -> week)
    deadlines = await db.execute(
        select(DeadlineItem, AccountingClient.name)
        .join(AccountingClient, AccountingClient.id == DeadlineItem.client_id)
        .where(
            and_(
                DeadlineItem.tenant_id == tenant_id,
                DeadlineItem.status == "pending",
                DeadlineItem.due_date <= week_limit,
            )
        )
        .order_by(DeadlineItem.due_date.asc())
        .limit(_SOURCE_LIMIT)
    )
    for deadline, client_name in deadlines.all():
        code = codigo_pelo_titulo(deadline.title)
        if deadline.due_date < today:
            group, risk, suffix = "critical", "critical", " — em atraso"
        elif deadline.due_date == today:
            group, risk, suffix = "today", "high", " — vence hoje"
        else:
            group, risk, suffix = "week", "medium", ""
        items.append(
            _item(
                id=f"deadline-{deadline.id}",
                group=group,
                type="obligation",
                title=f"{deadline.title}{suffix}",
                client=client_name,
                competence=deadline.due_date.strftime("%Y-%m"),
                deadline=deadline.due_date.isoformat(),
                risk=risk,
                status=deadline.status,
                primary_label="Ver obrigação",
                primary_href="/obrigacoes",
                client_id=deadline.client_id,
                due=deadline.due_date,
                code=code,
            )
        )

    # 1b. Obrigações do calendário (motor de obrigações) abertas até a semana
    instances = await db.execute(
        select(ObligationInstance, ObligationRule.code, ObligationRule.name, AccountingClient.name)
        .join(AccountingClient, AccountingClient.id == ObligationInstance.client_id)
        .outerjoin(ObligationRule, ObligationRule.id == ObligationInstance.rule_id)
        .where(
            and_(
                ObligationInstance.tenant_id == tenant_id,
                ObligationInstance.status.in_(_OPEN_INSTANCE_STATUSES),
                ObligationInstance.due_date <= week_limit,
            )
        )
        .order_by(ObligationInstance.due_date.asc())
        .limit(_SOURCE_LIMIT)
    )
    for instance, rule_code, rule_name, client_name in instances.all():
        if instance.due_date < today:
            group, risk, suffix = "critical", "critical", " — em atraso"
        elif instance.due_date == today:
            group, risk, suffix = "today", "high", " — vence hoje"
        else:
            group, risk, suffix = "week", "medium", ""
        name = rule_name or rule_code or "Obrigação"
        items.append(
            _item(
                id=f"obligation-{instance.id}",
                group=group,
                type="obligation",
                title=f"{name}{suffix}",
                client=client_name,
                competence=instance.competence_month.strftime("%Y-%m"),
                deadline=instance.due_date.isoformat(),
                risk=risk,
                status=instance.status,
                primary_label="Ver obrigação",
                primary_href="/obrigacoes",
                client_id=instance.client_id,
                due=instance.due_date,
                code=rule_code or codigo_pelo_titulo(name),
            )
        )

    # 2. Unresolved fiscal mailbox messages
    messages = await db.execute(
        select(FiscalMailboxMessage)
        .where(
            and_(
                FiscalMailboxMessage.tenant_id == tenant_id,
                FiscalMailboxMessage.status.in_(["unread", "read", "in_progress"]),
                FiscalMailboxMessage.risk.in_(["critical", "high", "medium"]),
            )
        )
        .order_by(FiscalMailboxMessage.received_at.desc().nullslast())
        .limit(_SOURCE_LIMIT)
    )
    for msg in messages.scalars().all():
        group = "critical" if msg.risk in ("critical", "high") else "week"
        items.append(
            _item(
                id=f"mailbox-{msg.id}",
                group=group,
                type="ecac",
                title=msg.subject,
                client=msg.client_name or "—",
                competence=None,
                deadline=msg.deadline.date().isoformat() if msg.deadline else None,
                risk=msg.risk,
                status=msg.status,
                primary_label="Ver mensagem",
                primary_href="/caixa-postal-fiscal",
                client_id=msg.client_id,
                due=msg.deadline.date() if msg.deadline else None,
                severity=msg.risk,
            )
        )

    # 3. Unpaid tax guides due within the window
    guides = await db.execute(
        select(TaxGuide, AccountingClient.name)
        .join(AccountingClient, AccountingClient.id == TaxGuide.client_id)
        .where(
            and_(
                TaxGuide.tenant_id == tenant_id,
                TaxGuide.status.notin_(_PAID_GUIDE_STATUSES),
                TaxGuide.vencimento <= week_limit,
            )
        )
        .order_by(TaxGuide.vencimento.asc())
        .limit(_SOURCE_LIMIT)
    )
    for guide, client_name in guides.all():
        if guide.vencimento < today:
            group, risk = "critical", "critical"
        elif guide.vencimento == today:
            group, risk = "today", "high"
        else:
            group, risk = "week", "medium"
        items.append(
            _item(
                id=f"guide-{guide.id}",
                group=group,
                type="guide",
                title=f"{guide.tipo} — pagamento pendente",
                client=client_name,
                competence=guide.competencia.strftime("%Y-%m") if guide.competencia else None,
                deadline=guide.vencimento.isoformat(),
                risk=risk,
                status=guide.status,
                primary_label="Ver guia",
                primary_href=f"/guias/{guide.id}",
                client_id=guide.client_id,
                due=guide.vencimento,
                code=guide.tipo,
                amount=guide.valor,
            )
        )

    # 4. Certificates expiring within 30 days
    certificates = await db.execute(
        select(DigitalCertificate, AccountingClient.name)
        .join(AccountingClient, AccountingClient.id == DigitalCertificate.client_id)
        .where(
            and_(
                DigitalCertificate.tenant_id == tenant_id,
                DigitalCertificate.status == "valid",
                DigitalCertificate.valid_until >= today,
                DigitalCertificate.valid_until <= cert_limit,
            )
        )
        .order_by(DigitalCertificate.valid_until.asc())
        .limit(_SOURCE_LIMIT)
    )
    for cert, client_name in certificates.all():
        days_left = (cert.valid_until - today).days
        group, risk = _cert_bucket(days_left)
        items.append(
            _item(
                id=f"certificate-{cert.id}",
                group=group,
                type="certificate",
                title=f"Certificado vencendo em {days_left} dia{'s' if days_left != 1 else ''}",
                client=client_name,
                competence=None,
                deadline=cert.valid_until.isoformat(),
                risk=risk,
                status="expiring",
                primary_label="Renovar certificado",
                primary_href="/certificados",
                client_id=cert.client_id,
                due=cert.valid_until,
            )
        )

    # 4b. Certificados A1 do cofre (emissão de NFS-e) vencendo em 30 dias
    from app.domain.certificados.models import CertificadoA1

    agora_utc = datetime.now(timezone.utc)
    cofre_rows = await db.execute(
        select(CertificadoA1, AccountingClient.name)
        .outerjoin(AccountingClient, AccountingClient.id == CertificadoA1.client_id)
        .where(
            and_(
                CertificadoA1.tenant_id == tenant_id,
                CertificadoA1.status == "valido",
                CertificadoA1.valido_ate >= agora_utc,
                CertificadoA1.valido_ate <= agora_utc + timedelta(days=CERT_WARNING_DAYS),
            )
        )
        .order_by(CertificadoA1.valido_ate.asc())
        .limit(_SOURCE_LIMIT)
    )
    for cert, client_name in cofre_rows.all():
        fim = cert.valido_ate if cert.valido_ate.tzinfo else cert.valido_ate.replace(tzinfo=timezone.utc)
        days_left = max((fim.date() - today).days, 0)
        group, risk = _cert_bucket(days_left)
        items.append(
            _item(
                id=f"certificado-a1-{cert.id}",
                group=group,
                type="certificate",
                title=(
                    f"Certificado de emissão de NFS-e vencendo em {days_left} dia"
                    f"{'s' if days_left != 1 else ''}"
                ),
                client=client_name or "Escritório",
                competence=None,
                deadline=fim.date().isoformat(),
                risk=risk,
                status="expiring",
                primary_label="Renovar certificado",
                primary_href="/certificados",
                client_id=cert.client_id,
                due=fim.date(),
            )
        )

    # 5. Documentos: os que o cliente mandou pelo portal e o escritório ainda
    # não conferiu ("review") e os pedidos que esperam o cliente ("missing",
    # "expired"). Antes o filtro era status "pending", que documento não usa,
    # e esta seção nunca aparecia.
    documents = await db.execute(
        select(ClientDocument, AccountingClient.name)
        .join(AccountingClient, AccountingClient.id == ClientDocument.client_id)
        .where(
            and_(
                ClientDocument.tenant_id == tenant_id,
                ClientDocument.status.in_(("review", "missing", "expired")),
            )
        )
        .order_by(ClientDocument.created_at.desc())
        .limit(_SOURCE_LIMIT)
    )
    for doc, client_name in documents.all():
        if doc.status == "review":
            items.append(
                _item(
                    id=f"document-{doc.id}",
                    group="today",
                    type="document",
                    title=f"Conferir documento recebido: {doc.name}",
                    client=client_name,
                    competence=None,
                    deadline=None,
                    risk="medium",
                    status="review",
                    primary_label="Conferir",
                    primary_href="/documentos?status=review",
                    client_id=doc.client_id,
                )
            )
            continue
        items.append(
            _item(
                id=f"document-{doc.id}",
                group="waiting_client",
                type="document",
                title=f"Documento pendente: {doc.name}",
                client=client_name,
                competence=None,
                deadline=None,
                risk="medium",
                status=doc.status,
                responsible="Cliente",
                primary_label="Ver documentos",
                primary_href="/documentos?status=missing",
                client_id=doc.client_id,
            )
        )

    overdue = await _overdue_by_client(db, tenant_id, today)
    return {"items": sort_focus_items(_score_items(items, overdue, today))}


@router.get("/score-rules")
async def get_score_rules(current_user: User = Depends(get_current_user)):
    """Regras da pontuação do Foco (PRI-01): faixas, tabela de multas e base legal."""
    return regras_publicas()


@router.get("/first-steps")
async def get_first_steps(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Primeiros passos da conta nova (PAI-01), marcados pelos dados reais.

    Cada passo fica feito sozinho quando o dado existe: clientes ativos,
    um A1 no cofre, cadastro fiscal completo (regime, CNAE e município) e
    ao menos um convite ou acesso ao portal do cliente.
    """
    from app.domain.certificados.models import CertificadoA1

    tenant_id: uuid.UUID = current_user.tenant_id
    active = and_(
        AccountingClient.tenant_id == tenant_id,
        AccountingClient.status == "active",
    )

    active_clients = await db.scalar(select(func.count()).select_from(AccountingClient).where(active)) or 0

    certificates = await db.scalar(
        select(func.count()).select_from(CertificadoA1).where(CertificadoA1.tenant_id == tenant_id)
    ) or 0

    incomplete_registry = await db.scalar(
        select(func.count())
        .select_from(AccountingClient)
        .where(
            and_(
                active,
                or_(
                    and_(AccountingClient.tax_regime.is_(None), AccountingClient.regime_tributario.is_(None)),
                    and_(AccountingClient.cnae.is_(None), AccountingClient.cnae_code.is_(None)),
                    AccountingClient.municipio_ibge.is_(None),
                ),
            )
        )
    ) or 0

    invites = await db.scalar(
        select(func.count()).select_from(ClientPortalInvite).where(ClientPortalInvite.tenant_id == tenant_id)
    ) or 0
    portal_users = await db.scalar(
        select(func.count())
        .select_from(AccountingClient)
        .where(and_(active, AccountingClient.portal_user_id.is_not(None)))
    ) or 0

    steps = [
        {
            "id": "clients",
            "label": "Cadastrar ou importar seus clientes",
            "description": "Pelo CNPJ, um a um, ou por planilha.",
            "href": "/clientes",
            "done": active_clients > 0,
        },
        {
            "id": "certificate",
            "label": "Enviar um certificado A1 para o cofre",
            "description": "O A1 fica cifrado e o painel avisa quando estiver perto de vencer.",
            "href": "/certificados",
            "done": certificates > 0,
        },
        {
            "id": "registry",
            "label": "Conferir regime, CNAE e município dos clientes",
            "description": "Com esses dados o calendário de obrigações sai certo.",
            "href": "/clientes",
            "done": active_clients > 0 and incomplete_registry == 0,
        },
        {
            "id": "portal",
            "label": "Convidar um cliente para o portal",
            "description": "O cliente vê guias, documentos pedidos e o andamento do mês.",
            "href": "/clientes",
            "done": invites > 0 or portal_users > 0,
        },
    ]
    return {
        "steps": steps,
        "completed": sum(1 for step in steps if step["done"]),
        "total": len(steps),
        "active_clients": active_clients,
    }
