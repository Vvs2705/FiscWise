"""Fila da consulta de situação fiscal no e-CAC (SITFIS pelo SERPRO).

Kind `ecac.sitfis`, payload {"client_id", "tenant_id"}, chave
"ecac.sitfis:<client_id>" (um pedido por cliente na fila de cada vez).

No Cloud Run a instância desliga: a consulta não roda em BackgroundTasks, e
sim na fila `background_jobs`, disparada logo após o commit (kick) e retomada
pelo tick. O SITFIS pode pedir espera: `SitfisEmProcessamento` vira JobRetry
com o tempo que o SERPRO pediu.
"""

from __future__ import annotations

import uuid
from typing import Any, Dict

from app.services.job_queue import JobContext, JobRetry, PermanentJobError, enqueue, job_handler

ECAC_SITFIS = "ecac.sitfis"


def chave_sitfis(client_id: uuid.UUID) -> str:
    return f"{ECAC_SITFIS}:{client_id}"


async def enfileirar_sitfis(db, client_id: uuid.UUID, tenant_id: uuid.UUID):
    return await enqueue(
        db,
        ECAC_SITFIS,
        {"client_id": str(client_id), "tenant_id": str(tenant_id)},
        tenant_id=tenant_id,
        idempotency_key=chave_sitfis(client_id),
        requeue_if_finished=True,
        max_attempts=5,
    )


@job_handler(ECAC_SITFIS)
async def handle_ecac_sitfis(ctx: JobContext) -> Dict[str, Any]:
    from app.domain.certificados import cofre
    from app.domain.ecac.integrations.factory import (
        EcacProviderNotConfiguredError,
        build_ecac_provider,
    )
    from app.domain.ecac.integrations.integra_contador import SitfisEmProcessamento
    from app.domain.ecac.integrations.serpro_cliente import ErroSerpro
    from app.domain.ecac.repository import EcacRepository
    from app.domain.ecac.service import EcacService

    client_id = uuid.UUID(str(ctx.payload["client_id"]))
    tenant_id = uuid.UUID(str(ctx.payload["tenant_id"]))
    if ctx.tenant_id is None or tenant_id != ctx.tenant_id:
        raise PermanentJobError("tenant_id do payload difere do job")

    try:
        provider = await build_ecac_provider(ctx.db, tenant_id)
    except (EcacProviderNotConfiguredError, cofre.CofreIndisponivel, cofre.CertificadoIndisponivel) as exc:
        raise PermanentJobError(str(exc)) from exc

    service = EcacService(EcacRepository(ctx.db))
    try:
        situacao = await service.refresh_fiscal_situation_sync(client_id, tenant_id, provider)
    except SitfisEmProcessamento as exc:
        raise JobRetry(str(exc), delay_s=max(exc.espera_s, 30.0)) from exc
    except ErroSerpro as exc:
        if exc.transitorio:
            raise JobRetry(str(exc), delay_s=300.0) from exc
        raise PermanentJobError(str(exc)) from exc
    return {"client_id": str(client_id), "status_geral": situacao.status_geral}
