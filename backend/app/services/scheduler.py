"""Background Task Scheduler for FiscWise

Manages scheduled tasks like automatic monthly billing generation.
"""

import logging
from datetime import datetime, timedelta, timezone
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
import pytz

logger = logging.getLogger(__name__)

# Competência, "dia 1" e D-n são datas de Brasília: em UTC o job do dia 1
# às 02:00 caía às 23:00 do último dia do mês anterior.
TZ_BR = pytz.timezone("America/Sao_Paulo")

# Rotina que vale em toda máquina (memória do próprio processo).
_PER_PROCESS_JOBS = {"cleanup_auth_rate_limiter"}

scheduler: AsyncIOScheduler = None


def init_scheduler():
    """Initialize the APScheduler instance."""
    global scheduler
    if scheduler is None:
        scheduler = AsyncIOScheduler(timezone=pytz.UTC)


def _job_definitions():
    """Rotinas agendadas (fonte única para os dois modos de execução).

    Horários de negócio no fuso de Brasília. Usado pelo APScheduler (SCHEDULER_MODE=internal) e pelo
    tick externo do Cloud Scheduler (SCHEDULER_MODE=external).
    """
    return [
        # Monthly billing generation on the 1st of each month at 2:00 (Brasília)
        ("generate_monthly_billing", "Generate Monthly Billing",
         generate_monthly_billing_scheduled,
         CronTrigger(day=1, hour=2, minute=0, timezone=TZ_BR)),
        # Obligation engine on the 1st of each month at 3:00 (Brasília)
        # Runs after billing (2:00 AM) to avoid DB contention
        ("generate_obligations", "Generate Monthly Fiscal Obligations",
         generate_obligations_scheduled,
         CronTrigger(day=1, hour=3, minute=0, timezone=TZ_BR)),
        # Weekly document pending notifications — every Monday at 09:00 (Brasília)
        ("notify_pending_documents", "Weekly Pending Document Notifications",
         notify_pending_documents_scheduled,
         CronTrigger(day_of_week="mon", hour=9, minute=0, timezone=TZ_BR)),
        # Limpa entradas expiradas do rate limiter a cada hora (evita memory leak)
        ("cleanup_auth_rate_limiter", "Auth Rate Limiter Cleanup",
         cleanup_auth_rate_limiter,
         CronTrigger(minute=0, timezone=pytz.UTC)),
        # Fila de trabalho em Postgres: toda hora varre notas em `queued` e
        # processa os jobs pendentes (o que o kick pós-requisição não terminou
        # porque a instância foi desligada). Orçamento de ~5 min por tick.
        ("process_job_queue", "Process Background Job Queue",
         process_job_queue,
         CronTrigger(minute=0, timezone=pytz.UTC)),
        # Troca para plano mais barato que chegou ao fim do período pago — toda hora
        ("aplicar_trocas_de_plano", "Apply Scheduled Plan Changes",
         aplicar_trocas_de_plano_scheduled,
         CronTrigger(minute=0, timezone=pytz.UTC)),
        # Payment reminders daily at 8:00 (Brasília)
        ("send_payment_reminders", "Send Payment Reminders",
         send_payment_reminders_scheduled,
         CronTrigger(hour=8, minute=0, timezone=TZ_BR)),
        # Retenção do log do sync offline (90 dias) — todo dia 04:30 (Brasília)
        ("purge_sync_events", "Purge Old Sync Events",
         purge_sync_events_scheduled,
         CronTrigger(hour=4, minute=30, timezone=TZ_BR)),
        # Certificados digitais que vencem em 30 e em 15 dias (CER-03) — 08:00 (Brasília)
        ("avisar_certificados_vencendo", "Certificate Expiry Notices",
         avisar_certificados_vencendo_scheduled,
         CronTrigger(hour=8, minute=0, timezone=TZ_BR)),
        # Avisos do teste grátis (3 dias, 1 dia, no dia e depois de vencer) — 09:00 (Brasília)
        ("avisar_fim_do_teste", "Trial Ending Notices",
         avisar_fim_do_teste_scheduled,
         CronTrigger(hour=9, minute=0, timezone=TZ_BR)),
        # Oferta de reconquista (5 dias após vencer), lembrete e reajuste do mensal — 10:00 (Brasília)
        ("oferta_reconquista", "Retention Offer",
         oferta_reconquista_scheduled,
         CronTrigger(hour=10, minute=0, timezone=TZ_BR)),
        # Exclusão automática de contas vencidas há 60 dias (aviso 72 h antes) — 03:30 (Brasília)
        ("excluir_dados_vencidos", "Expired Account Data Deletion",
         excluir_dados_vencidos_scheduled,
         CronTrigger(hour=3, minute=30, timezone=TZ_BR)),
    ]


async def start_scheduler():
    """Start the in-process scheduler (SCHEDULER_MODE=internal only).

    Em SCHEDULER_MODE=external (Cloud Run com scale-to-zero) o processo pode
    ser desligado a qualquer momento, então as rotinas são disparadas pelo
    Cloud Scheduler via POST /api/v1/internal/tick (ver run_due_jobs).
    """
    from app.core.config import settings

    if settings.SCHEDULER_MODE == "external":
        logger.info("SCHEDULER_MODE=external — APScheduler desligado; rotinas via /api/v1/internal/tick")
        return

    init_scheduler()

    # RUN_SCHEDULER=false (modo internal com 2+ máquinas): só a limpeza local roda
    # aqui, senão cobrança e lembretes saem em dobro.
    if not settings.RUN_SCHEDULER:
        logger.info("RUN_SCHEDULER=false: jobs de negócio desligados nesta máquina")
    for job_id, name, func, trigger in _job_definitions():
        if not settings.RUN_SCHEDULER and job_id not in _PER_PROCESS_JOBS:
            continue
        scheduler.add_job(func, trigger, id=job_id, name=name, replace_existing=True)

    if not scheduler.running:
        scheduler.start()
        logger.info("Scheduler started successfully")


def due_job_ids(now: datetime) -> list[str]:
    """IDs das rotinas cujo horário cai na hora cheia de `now` (UTC)."""
    if now.tzinfo is None:
        now = pytz.UTC.localize(now)
    window_start = now.astimezone(pytz.UTC).replace(minute=0, second=0, microsecond=0)
    window_end = window_start + timedelta(hours=1)
    due = []
    for job_id, _name, _func, trigger in _job_definitions():
        next_fire = trigger.get_next_fire_time(None, window_start)
        if next_fire is not None and next_fire < window_end:
            due.append(job_id)
    return due


async def run_due_jobs(now: datetime | None = None) -> dict:
    """Executa, em sequência, as rotinas devidas nesta hora.

    Chamado de hora em hora pelo Cloud Scheduler. Roda dentro da requisição
    (e não em background) porque no Cloud Run a CPU só fica alocada enquanto
    a requisição está aberta.
    """
    now = now or datetime.now(pytz.UTC)
    due = set(due_job_ids(now))
    results: dict[str, str] = {}
    for job_id, _name, func, _trigger in _job_definitions():
        if job_id not in due:
            continue
        try:
            await func()
            results[job_id] = "ok"
        except Exception as exc:  # each job already logs; never abort the tick
            logger.error("Scheduled job %s failed: %s", job_id, exc, exc_info=True)
            results[job_id] = "error"
    logger.info("Scheduler tick at %s ran: %s", now.isoformat(), results or "nothing due")
    return {"at": now.isoformat(), "jobs": results}


async def generate_obligations_scheduled():
    """
    Scheduled task to generate monthly fiscal obligations.
    Runs on the 1st of each month at 3:00 (Brasília).
    """
    from app.core.deps import get_sessionmaker
    from app.services.obligation_engine import generate_obligations_for_month

    try:
        now = datetime.now(TZ_BR)
        # Generate for PREVIOUS month (we're on day 1 of the new month)
        if now.month == 1:
            year, month = now.year - 1, 12
        else:
            year, month = now.year, now.month - 1

        async_session = get_sessionmaker()
        async with async_session() as db:
            summary = await generate_obligations_for_month(db, year, month)
            logger.info(
                f"Obligation generation scheduled task completed: {summary}"
            )
    except Exception as e:
        logger.error(f"Error in scheduled obligation generation: {str(e)}")


async def notify_pending_documents_scheduled():
    """
    Weekly scheduled task: send pending document notifications to clients.
    Runs every Monday at 09:00 AM UTC.
    """
    from app.core.deps import get_sessionmaker
    from app.services.notification_engine import notify_pending_documents_all_tenants

    try:
        async_session = get_sessionmaker()
        async with async_session() as db:
            summary = await notify_pending_documents_all_tenants(db)
            logger.info("Weekly document notification job completed: %s", summary)
    except Exception as exc:
        logger.error("Error in weekly document notification job: %s", exc, exc_info=True)


async def stop_scheduler():
    """Stop the scheduler."""
    global scheduler
    if scheduler and scheduler.running:
        scheduler.shutdown()
        logger.info("Scheduler stopped")


async def cleanup_auth_rate_limiter():
    """
    Remove entradas expiradas do rate limiter de autenticação.
    Roda a cada hora para evitar memory leak em deploys long-running.
    """
    from app.core.auth_rate_limiter import auth_rate_limiter
    removed = auth_rate_limiter.cleanup_expired()
    if removed:
        logger.info("Auth rate limiter cleanup: %d entradas removidas", removed)


async def generate_monthly_billing_scheduled():
    """
    Scheduled task to generate monthly billing.
    Runs on the 1st of each month.
    """
    from sqlalchemy import select, and_, or_
    import calendar

    from app.core.deps import _set_current_tenant_context, get_sessionmaker
    from app.models.operations import AccountingClient, AccountReceivable
    from app.models.tenant import SubscriptionStatus, Tenant

    try:
        # Get shared database sessionmaker
        async_session = get_sessionmaker()

        async with async_session() as db:
            # Get current month
            now = datetime.now(TZ_BR)
            year, month = now.year, now.month

            # Get all tenants
            # Tenant.is_active é um MÉTODO: `Tenant.is_active == True` virava where(False)
            # e a cobrança mensal nunca gerava nada, sem erro nenhum.
            result = await db.execute(
                select(Tenant).where(
                    Tenant.subscription_status.in_([SubscriptionStatus.TRIAL, SubscriptionStatus.ACTIVE])
                )
            )
            from app.core.plan_access import acesso_expirado

            # Conta vencida (só leitura) não ganha honorários novos.
            tenants = [t for t in result.scalars().all() if not acesso_expirado(t)]

            total_created = 0
            total_skipped = 0

            for tenant in tenants:
                await _set_current_tenant_context(db, tenant.id)

                # Find clients with monthly_fee > 0
                stmt = select(AccountingClient).where(
                    and_(
                        AccountingClient.tenant_id == tenant.id,
                        AccountingClient.monthly_fee > 0,
                        AccountingClient.status == "active"
                    )
                )
                result = await db.execute(stmt)
                clients = result.scalars().all()

                for client in clients:
                    # Idempotência pela competência (índice único no banco); o
                    # LIKE na descrição segue para honorários gerados antes da coluna.
                    competence = f"{year:04d}-{month:02d}"
                    existing = await db.execute(
                        select(AccountReceivable.id).where(
                            and_(
                                AccountReceivable.tenant_id == tenant.id,
                                AccountReceivable.client_id == client.id,
                                or_(
                                    AccountReceivable.competence == competence,
                                    AccountReceivable.description.like(f"Honorários - {competence}%"),
                                ),
                            )
                        ).limit(1)
                    )

                    if existing.scalar_one_or_none() is not None:
                        total_skipped += 1
                        continue

                    # Calculate due date
                    from datetime import date
                    max_day = calendar.monthrange(year, month)[1]
                    due_day = min(client.billing_day or max_day, max_day)
                    due_date = date(year, month, due_day)

                    # Create receivable
                    receivable = AccountReceivable(
                        tenant_id=tenant.id,
                        client_id=client.id,
                        description=f"Honorários - {competence}",
                        competence=competence,
                        amount=client.monthly_fee,
                        due_date=due_date,
                        status="pending",
                    )
                    db.add(receivable)
                    total_created += 1

                await db.commit()

            logger.info(
                f"Monthly billing scheduled task completed: "
                f"created={total_created}, skipped={total_skipped}"
            )

    except Exception as e:
        logger.error(f"Error in scheduled monthly billing generation: {str(e)}")


async def send_payment_reminders_scheduled():
    """
    Check receivables matching offsets (D-7, D-3, D0, D+1, D+3, D+7)
    and emit a 'payment.reminder' event for each.
    """
    from datetime import date, timedelta
    from sqlalchemy import select, and_
    from app.core.deps import get_sessionmaker
    from app.models.operations import AccountReceivable
    from app.core.audit import audit_log

    try:
        async_session = get_sessionmaker()
        async with async_session() as db:
            today = datetime.now(TZ_BR).date()
            target_dates = [
                today + timedelta(days=7),   # D-7
                today + timedelta(days=3),   # D-3
                today,                       # D0
                today - timedelta(days=1),   # D+1
                today - timedelta(days=3),   # D+3
                today - timedelta(days=7),   # D+7
            ]

            stmt = select(AccountReceivable).where(
                and_(
                    AccountReceivable.status != "paid",
                    AccountReceivable.status != "cancelled",
                    AccountReceivable.due_date.in_(target_dates)
                )
            )
            result = await db.execute(stmt)
            receivables = result.scalars().all()

            # Envio real ao cliente (e-mail via email_service) + NotificationMessage
            # com o status verdadeiro; o audit payment.reminder continua.
            # Idempotência: não reenvia se já existe mensagem do mesmo cliente com o
            # mesmo assunto (cobrança + vencimento) criada hoje (exceto 'failed').
            from app.core.deps import _set_current_tenant_context
            from app.models.notification import NotificationMessage
            from app.models.operations import AccountingClient
            from app.models.tenant import Tenant
            from app.core.plan_access import acesso_expirado
            from app.services.email_service import render_payment_reminder_email
            from app.services.notification_engine import deliver_client_email

            today_start = TZ_BR.localize(
                datetime(today.year, today.month, today.day)
            ).astimezone(timezone.utc)
            reminders_logged = 0
            counts = {"sent": 0, "skipped": 0, "failed": 0, "duplicate": 0}
            for receivable in receivables:
                await audit_log(
                    action="payment.reminder",
                    tenant_id=str(receivable.tenant_id),
                    details={
                        "receivable_id": str(receivable.id),
                        "client_id": str(receivable.client_id),
                        "amount": str(receivable.amount),
                        "due_date": receivable.due_date.isoformat(),
                        "status": receivable.status,
                    }
                )
                reminders_logged += 1

                try:
                    await _set_current_tenant_context(db, receivable.tenant_id)
                    due_label = receivable.due_date.strftime("%d/%m/%Y")
                    subject = (
                        f"Lembrete de pagamento: {receivable.description} "
                        f"(vencimento {due_label})"
                    )
                    already = await db.scalar(
                        select(NotificationMessage.id).where(
                            NotificationMessage.tenant_id == receivable.tenant_id,
                            NotificationMessage.client_id == receivable.client_id,
                            NotificationMessage.subject == subject,
                            NotificationMessage.created_at >= today_start,
                            NotificationMessage.status != "failed",
                        ).limit(1)
                    )
                    if already is not None:
                        counts["duplicate"] += 1
                        continue

                    client = await db.scalar(
                        select(AccountingClient).where(
                            AccountingClient.id == receivable.client_id,
                            AccountingClient.tenant_id == receivable.tenant_id,
                        )
                    )
                    tenant = await db.scalar(select(Tenant).where(Tenant.id == receivable.tenant_id))
                    if acesso_expirado(tenant):
                        # Conta vencida (só leitura): sem e-mail para os clientes dela.
                        counts["skipped"] += 1
                        continue
                    body, _html = render_payment_reminder_email(
                        client_name=client.name if client else "cliente",
                        description=receivable.description,
                        amount=f"{receivable.amount:.2f}".replace(".", ","),
                        due_date_label=due_label,
                        days_from_due=(today - receivable.due_date).days,
                        office_name=getattr(tenant, "name", None) or "Seu escritório contábil",
                    )
                    msg = await deliver_client_email(
                        db,
                        tenant_id=receivable.tenant_id,
                        client_id=receivable.client_id,
                        recipient=client.email if client else None,
                        subject=subject,
                        body=body,
                    )
                    await db.commit()
                    counts[msg.status] = counts.get(msg.status, 0) + 1
                except Exception as exc:  # um cliente com problema não para os demais
                    await db.rollback()
                    counts["failed"] += 1
                    logger.error(
                        "Payment reminder e-mail failed receivable=%s: %s", receivable.id, exc
                    )

            logger.info(
                f"Payment reminders scheduled task completed: "
                f"{reminders_logged} lembretes; e-mail {counts}."
            )
    except Exception as e:
        logger.error(f"Error in scheduled payment reminders: {str(e)}")


# Marcos do aviso do teste grátis: dias que faltam (em Brasília) → marco.
# -1 = venceu ontem (a conta ficou só leitura).
_MARCOS_TESTE = {3: "d3", 1: "d1", 0: "d0", -1: "vencido"}


async def avisar_fim_do_teste_scheduled(now: datetime | None = None) -> dict:
    """E-mail ao dono quando faltam 3 dias, 1 dia, no último dia e quando vence.

    Cada aviso sai uma vez só: a marca `aviso_teste:<escritório>:<marco>` vai
    para billing_webhook_events (provider "fiscwise"), cujo índice único
    segura a repetição mesmo se o Cloud Scheduler repetir o tick.
    """
    from sqlalchemy import and_, select
    from sqlalchemy.exc import IntegrityError

    from app.core.config import settings
    from app.core.deps import _set_current_tenant_context, get_sessionmaker
    from app.core.plan_access import RETENCAO_APOS_VENCER_DIAS
    from app.models.billing import BillingWebhookEvent, TenantSubscription
    from app.models.user import User, UserRole
    from app.services.email_service import render_aviso_teste_email, send_email

    agora = now or datetime.now(timezone.utc)
    hoje = agora.astimezone(TZ_BR).date()
    link = f"{settings.APP_URL.rstrip('/')}/assinatura"
    counts = {"sent": 0, "duplicate": 0, "failed": 0, "no_owner": 0}

    async_session = get_sessionmaker()
    async with async_session() as db:
        subs = (
            await db.execute(
                select(TenantSubscription).where(
                    and_(
                        TenantSubscription.status == "trialing",
                        TenantSubscription.trial_ends_at.is_not(None),
                        TenantSubscription.trial_ends_at >= agora - timedelta(days=2),
                        TenantSubscription.trial_ends_at <= agora + timedelta(days=4),
                    )
                )
            )
        ).scalars().all()

        for sub in subs:
            fim = sub.trial_ends_at
            if fim.tzinfo is None:  # SQLite devolve sem fuso
                fim = fim.replace(tzinfo=timezone.utc)
            fim_br = fim.astimezone(TZ_BR).date()
            marco = _MARCOS_TESTE.get((fim_br - hoje).days)
            if marco is None:
                continue
            try:
                await _set_current_tenant_context(db, sub.tenant_id)
                db.add(BillingWebhookEvent(
                    provider="fiscwise", event_id=f"aviso_teste:{sub.tenant_id}:{marco}",
                    event_type="aviso_teste", payload={"marco": marco},
                    processed=True, processed_at=agora,
                ))
                await db.flush()
            except IntegrityError:
                await db.rollback()
                counts["duplicate"] += 1
                continue

            dono = await db.scalar(
                select(User).where(
                    User.tenant_id == sub.tenant_id,
                    User.role == UserRole.OWNER,
                    User.is_active.is_(True),
                ).order_by(User.created_at).limit(1)
            )
            if dono is None:
                await db.commit()
                counts["no_owner"] += 1
                continue
            assunto, html = render_aviso_teste_email(
                marco,
                fim_label=fim_br.strftime("%d/%m/%Y"),
                link_assinar=link,
                retencao_label=(fim_br + timedelta(days=RETENCAO_APOS_VENCER_DIAS)).strftime("%d/%m/%Y"),
            )
            enviado = await send_email(
                to=dono.email, subject=assunto, html=html,
                idempotency_key=f"aviso_teste:{sub.tenant_id}:{marco}",
            )
            if enviado:
                await db.commit()
                counts["sent"] += 1
            else:
                # Sem envio (Resend fora ou desligado): desfaz a marca, para que
                # um novo disparo da rotina no mesmo dia tente de novo.
                await db.rollback()
                counts["failed"] += 1

    logger.info("Trial ending notices: %s", counts)
    return counts


async def avisar_certificados_vencendo_scheduled(now: datetime | None = None) -> dict:
    """Resumo diário, por escritório, dos certificados que vencem em 30 e 15 dias.

    Regras em app/services/aviso_certificados.py.
    """
    from app.core.deps import get_sessionmaker
    from app.services.aviso_certificados import avisar_certificados_vencendo

    return await avisar_certificados_vencendo(get_sessionmaker(), now)


async def oferta_reconquista_scheduled(now: datetime | None = None) -> dict:
    """Oferta para quem não assinou depois do teste (app.services.oferta).

    (a) envia a oferta 5 dias depois de vencer; (b) lembrete no 6º dia da
    oferta; (c) volta ao preço cheio o mensal que já teve a 1ª cobrança.
    Cada parte roda mesmo se a anterior falhar.
    """
    from app.core.deps import get_sessionmaker
    from app.services.oferta import enviar_lembretes, enviar_ofertas_novas, reconciliar_reajustes

    agora = now or datetime.now(timezone.utc)
    resultado: dict = {}
    async_session = get_sessionmaker()
    for nome, func in (
        ("ofertas", enviar_ofertas_novas),
        ("lembretes", enviar_lembretes),
        ("reajustes", reconciliar_reajustes),
    ):
        async with async_session() as db:
            try:
                resultado[nome] = await func(db, agora)
            except Exception as exc:  # uma parte com problema não para as outras
                await db.rollback()
                logger.error("Retention offer step %s failed: %s", nome, exc, exc_info=True)
                resultado[nome] = "error"
    logger.info("Retention offer job: %s", resultado)
    return resultado


async def aplicar_trocas_de_plano_scheduled(now: datetime | None = None) -> dict:
    """Aplica as trocas de plano agendadas cuja data chegou (services/troca_plano.py)."""
    from app.core.deps import get_sessionmaker
    from app.services.troca_plano import aplicar_trocas_vencidas

    async with get_sessionmaker()() as db:
        resultado = await aplicar_trocas_vencidas(db, now)
    logger.info("Scheduled plan changes: %s", resultado)
    return resultado


SYNC_EVENTS_RETENTION_DAYS = 90


async def excluir_dados_vencidos_scheduled(now: datetime | None = None) -> dict:
    """Aviso (72 h antes) e exclusão dos dados de contas vencidas há 60 dias.

    Regras e travas em app/services/exclusao_dados.py. Interruptor:
    EXCLUSAO_AUTOMATICA_ATIVA=false só avisa, nunca exclui.
    """
    from app.core.deps import get_sessionmaker
    from app.services.exclusao_dados import processar

    return await processar(get_sessionmaker(), now)


async def purge_sync_events_scheduled():
    """Apaga sync_events com mais de 90 dias (OFFLINE_SYNC.md 5.3).

    Escritório por escritório, com o contexto de tenant da RLS aplicado.
    """
    from datetime import timezone as _tz
    from sqlalchemy import delete, select

    from app.core.deps import _set_current_tenant_context, get_sessionmaker
    from app.models.sync import SyncEvent
    from app.models.tenant import Tenant

    try:
        cutoff = datetime.now(_tz.utc) - timedelta(days=SYNC_EVENTS_RETENTION_DAYS)
        async with get_sessionmaker()() as db:
            tenant_ids = list((await db.execute(select(Tenant.id))).scalars().all())
            removed = 0
            for tenant_id in tenant_ids:
                await _set_current_tenant_context(db, tenant_id)
                result = await db.execute(
                    delete(SyncEvent).where(
                        SyncEvent.tenant_id == tenant_id,
                        SyncEvent.received_at < cutoff,
                    )
                )
                removed += result.rowcount or 0
                await db.commit()
            logger.info("Sync events retention: %d eventos removidos", removed)
    except Exception as exc:
        logger.error("Error in sync events retention job: %s", exc, exc_info=True)


async def process_job_queue():
    """Processa a fila `background_jobs` (ver app/services/job_queue.py)."""
    from app.services.job_queue import run_tick

    summary = await run_tick()
    logger.info("Job queue tick: %s", summary)
    return summary
