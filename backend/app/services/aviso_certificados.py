"""Aviso por e-mail de certificado digital perto de vencer (CER-03, Lote N4).

Uma vez por dia (08:00 em Brasília, pelo tick do scheduler) cada escritório
recebe UM e-mail com os certificados que entraram em um marco:

- "d30": faltam de 16 a 30 dias;
- "d15": faltam 15 dias ou menos (até o dia do vencimento).

São as mesmas faixas do Foco de hoje e do painel (focus.py: até 15 dias é
crítico, de 16 a 30 é atenção). Entram as duas fontes:

- cofre A1 (`certificados_a1`): a validade é a lida do próprio .pfx com
  cryptography (`not_valid_after_utc`, validacao.py) no envio do arquivo;
- vencimentos registrados à mão (`digital_certificates`, A1 ou A3).

Cada certificado é avisado uma vez por marco. A marca
`aviso_cert:<origem>:<id>:<validade>:<marco>` vai para billing_webhook_events
(provider "fiscwise", o mesmo truque dos avisos do teste grátis): o índice
único segura a repetição mesmo se o tick rodar duas vezes, e a validade na
chave faz um certificado renovado (data nova) voltar a ser avisado.

Sem envio (Resend desligado ou fora do ar) a marca é desfeita, e o próximo
disparo tenta de novo.
"""

from __future__ import annotations

import html as _html
import logging
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import pytz
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = logging.getLogger(__name__)

TZ_BR = pytz.timezone("America/Sao_Paulo")

# Mesmas faixas do Foco de hoje (focus.py CERT_CRITICAL_DAYS / CERT_WARNING_DAYS).
DIAS_CRITICO = 15
DIAS_ATENCAO = 30

ORIGEM_COFRE = "a1"
ORIGEM_REGISTRO = "venc"


@dataclass(frozen=True)
class CertificadoVencendo:
    origem: str
    id: uuid.UUID
    descricao: str
    cliente: str
    tipo: str
    validade: date
    dias: int

    @property
    def marco(self) -> str:
        return "d15" if self.dias <= DIAS_CRITICO else "d30"

    @property
    def chave(self) -> str:
        return f"aviso_cert:{self.origem}:{self.id}:{self.validade.isoformat()}:{self.marco}"


def _como_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


async def _certificados_do_escritorio(
    db: AsyncSession, tenant_id: uuid.UUID, hoje: date
) -> list[CertificadoVencendo]:
    """Certificados válidos que vencem de hoje até daqui a 30 dias."""
    from app.domain.certificados.models import CertificadoA1, STATUS_VALIDO
    from app.models.operations import AccountingClient, DigitalCertificate

    limite = hoje + timedelta(days=DIAS_ATENCAO)
    itens: list[CertificadoVencendo] = []

    # Janela em UTC folgada de um dia de cada lado; o corte exato é pela data
    # em Brasília logo abaixo.
    inicio_utc = TZ_BR.localize(datetime(hoje.year, hoje.month, hoje.day)).astimezone(timezone.utc)
    fim_utc = inicio_utc + timedelta(days=DIAS_ATENCAO + 1)
    cofre = await db.execute(
        select(CertificadoA1, AccountingClient.name)
        .outerjoin(AccountingClient, AccountingClient.id == CertificadoA1.client_id)
        .where(
            and_(
                CertificadoA1.tenant_id == tenant_id,
                CertificadoA1.status == STATUS_VALIDO,
                CertificadoA1.valido_ate >= inicio_utc,
                CertificadoA1.valido_ate < fim_utc,
            )
        )
    )
    for cert, cliente in cofre.all():
        validade = _como_utc(cert.valido_ate).astimezone(TZ_BR).date()
        dias = (validade - hoje).days
        if 0 <= dias <= DIAS_ATENCAO:
            itens.append(CertificadoVencendo(
                origem=ORIGEM_COFRE, id=cert.id,
                descricao=cert.titular_nome or "Certificado A1",
                cliente=cliente or "Escritório", tipo="A1 (cofre)",
                validade=validade, dias=dias,
            ))

    registrados = await db.execute(
        select(DigitalCertificate, AccountingClient.name)
        .join(AccountingClient, AccountingClient.id == DigitalCertificate.client_id)
        .where(
            and_(
                DigitalCertificate.tenant_id == tenant_id,
                DigitalCertificate.status == "valid",
                DigitalCertificate.bloqueado.is_(False),
                DigitalCertificate.valid_until >= hoje,
                DigitalCertificate.valid_until <= limite,
            )
        )
    )
    for cert, cliente in registrados.all():
        itens.append(CertificadoVencendo(
            origem=ORIGEM_REGISTRO, id=cert.id,
            descricao=cert.label, cliente=cliente or "—",
            tipo=(cert.certificate_type or "").upper() or "—",
            validade=cert.valid_until, dias=(cert.valid_until - hoje).days,
        ))

    itens.sort(key=lambda c: (c.dias, c.cliente.casefold(), c.descricao.casefold()))
    return itens


async def _destinatarios(db: AsyncSession, tenant_id: uuid.UUID) -> list[str]:
    """E-mails do dono e dos administradores ativos (sem repetir)."""
    from app.models.user import User, UserRole

    rows = await db.execute(
        select(User.email).where(
            User.tenant_id == tenant_id,
            User.role.in_([UserRole.OWNER, UserRole.ADMIN]),
            User.is_active.is_(True),
        ).order_by(User.created_at)
    )
    vistos: dict[str, str] = {}
    for (email,) in rows.all():
        if email and email.lower() not in vistos:
            vistos[email.lower()] = email
    return list(vistos.values())


def _plural_dias(n: int) -> str:
    if n == 0:
        return "vence hoje"
    return f"{n} dia{'s' if n != 1 else ''}"


def render_aviso_certificados_email(
    itens: list[CertificadoVencendo], link: str
) -> tuple[str, str]:
    """Assunto e HTML do resumo diário de certificados perto de vencer."""
    from app.services.email_service import _BORDER, _BRAND, _INK, _MUTED, _base_layout

    criticos = sum(1 for c in itens if c.marco == "d15")
    total = len(itens)
    if total == 1:
        assunto = (
            "Certificado digital vence em até 15 dias" if criticos
            else "Certificado digital vence em até 30 dias"
        )
    else:
        assunto = (
            f"{total} certificados digitais vencem em até 15 dias" if criticos == total
            else f"{total} certificados digitais vencem em até 30 dias"
        )

    linhas = []
    for c in itens:
        cor = "#B91C1C" if c.marco == "d15" else "#B45309"
        linhas.append(
            f'<tr>'
            f'<td style="padding:8px 6px;border-top:1px solid {_BORDER};font-size:13px;color:{_INK};">'
            f'{_html.escape(c.cliente)}<br><span style="color:{_MUTED};">{_html.escape(c.descricao)}'
            f' · {_html.escape(c.tipo)}</span></td>'
            f'<td style="padding:8px 6px;border-top:1px solid {_BORDER};font-size:13px;color:{_INK};white-space:nowrap;">'
            f'{c.validade.strftime("%d/%m/%Y")}</td>'
            f'<td style="padding:8px 6px;border-top:1px solid {_BORDER};font-size:13px;font-weight:600;color:{cor};white-space:nowrap;">'
            f'{_plural_dias(c.dias)}</td>'
            f'</tr>'
        )
    intro = (
        "Estes certificados digitais vencem em breve. Sem certificado válido, "
        "não dá para assinar nem acessar serviços da Receita em nome do cliente. "
        "Providencie a renovação com a certificadora."
    )
    inner = f"""\
<h1 style="margin:0 0 12px 0;font-size:18px;color:{_INK};">{_html.escape(assunto)}</h1>
<p style="margin:0 0 16px 0;font-size:14px;line-height:1.6;color:{_MUTED};">{_html.escape(intro)}</p>
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin:0 0 20px 0;border-collapse:collapse;">
  <tr>
    <th align="left" style="padding:6px;font-size:12px;color:{_MUTED};font-weight:600;">Cliente e certificado</th>
    <th align="left" style="padding:6px;font-size:12px;color:{_MUTED};font-weight:600;">Validade</th>
    <th align="left" style="padding:6px;font-size:12px;color:{_MUTED};font-weight:600;">Faltam</th>
  </tr>
  {"".join(linhas)}
</table>
<div style="text-align:center;margin:0 0 20px 0;">
  <a href="{_html.escape(link, quote=True)}" style="display:inline-block;background-color:{_BRAND};color:#ffffff;text-decoration:none;font-weight:600;font-size:14px;padding:12px 24px;border-radius:8px;">Ver certificados</a>
</div>
<p style="margin:0;font-size:13px;line-height:1.6;color:{_MUTED};">
  Você recebe este aviso quando faltam 30 dias e de novo quando faltam 15 dias
  para cada certificado vencer.
</p>"""
    return assunto, _base_layout(inner)


async def avisar_certificados_vencendo(
    sessionmaker: async_sessionmaker, now: datetime | None = None
) -> dict:
    """Envia o resumo do dia a cada escritório que tem certificado em marco novo."""
    from app.core.config import settings
    from app.core.deps import _set_current_tenant_context
    from app.core.plan_access import acesso_expirado
    from app.models.billing import BillingWebhookEvent
    from app.models.tenant import Tenant
    from app.services import email_service

    agora = now or datetime.now(timezone.utc)
    hoje = _como_utc(agora).astimezone(TZ_BR).date()
    link = f"{settings.APP_URL.rstrip('/')}/certificados?aba=vencimentos"
    counts = {"sent": 0, "certificados": 0, "duplicate": 0, "failed": 0,
              "no_recipient": 0, "skipped_expired": 0}

    async with sessionmaker() as db:
        tenants = list((await db.execute(select(Tenant))).scalars().all())

    for tenant in tenants:
        async with sessionmaker() as db:
            try:
                if acesso_expirado(tenant):
                    counts["skipped_expired"] += 1
                    continue
                await _set_current_tenant_context(db, tenant.id)
                itens = await _certificados_do_escritorio(db, tenant.id, hoje)
                if not itens:
                    continue

                chaves = [c.chave for c in itens]
                ja_avisados = set((await db.execute(
                    select(BillingWebhookEvent.event_id).where(
                        BillingWebhookEvent.provider == "fiscwise",
                        BillingWebhookEvent.event_id.in_(chaves),
                    )
                )).scalars().all())
                novos = [c for c in itens if c.chave not in ja_avisados]
                counts["duplicate"] += len(itens) - len(novos)
                if not novos:
                    continue

                emails = await _destinatarios(db, tenant.id)
                if not emails:
                    counts["no_recipient"] += 1
                    continue

                for c in novos:
                    db.add(BillingWebhookEvent(
                        provider="fiscwise", event_id=c.chave,
                        event_type="aviso_certificado",
                        payload={"marco": c.marco, "origem": c.origem,
                                 "validade": c.validade.isoformat()},
                        processed=True, processed_at=agora,
                    ))
                try:
                    await db.flush()
                except IntegrityError:
                    # Outro tick gravou as marcas ao mesmo tempo: ele avisa.
                    await db.rollback()
                    counts["duplicate"] += len(novos)
                    continue

                assunto, corpo = render_aviso_certificados_email(novos, link)
                chave_envio = f"aviso_cert:{tenant.id}:{hoje.isoformat()}"
                enviados = 0
                for email in emails:
                    ok = await email_service.send_email(
                        to=email, subject=assunto, html=corpo,
                        idempotency_key=f"{chave_envio}:{email.lower()}",
                    )
                    enviados += 1 if ok else 0
                if enviados:
                    await db.commit()
                    counts["sent"] += 1
                    counts["certificados"] += len(novos)
                else:
                    await db.rollback()
                    counts["failed"] += 1
            except Exception as exc:  # um escritório com problema não para os outros
                await db.rollback()
                logger.error("Certificate expiry notice failed for tenant %s: %s",
                             tenant.id, exc, exc_info=True)
                counts["failed"] += 1

    logger.info("Certificate expiry notices: %s", counts)
    return counts
