import logging
import uuid
from typing import List, Optional, Any
from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, get_db
from app.models.user import User
from app.domain.ecac.service import EcacService
from app.domain.ecac.repository import EcacRepository
from app.domain.ecac.schemas import (
    EcacFiscalSituationResponse,
    EcacProxyCreate,
    EcacProxyResponse,
    EcacProxyUpdate,
    SerproCredencialEntrada,
    SerproCredencialResumo,
    SerproTesteResultado,
)
from app.domain.ecac.integrations.factory import (
    EcacProviderNotConfiguredError,
    checar_provider,
)
from app.domain.ecac import serpro_credenciais
from app.domain.ecac.jobs import enfileirar_sitfis
from app.domain.certificados import cofre
from app.services import job_queue
from app.models.operations import AccountingClient
from app.schemas.operations import AccountingClientResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ecac", tags=["e-CAC"])

def _tenant_id(current_user: User) -> uuid.UUID:
    return current_user.tenant_id

@router.get("/proxies", response_model=List[EcacProxyResponse])
async def list_proxies(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    repo = EcacRepository(db)
    service = EcacService(repo)
    return await service.list_proxies(_tenant_id(current_user))

@router.post("/proxies", response_model=EcacProxyResponse, status_code=status.HTTP_201_CREATED)
async def create_proxy(
    payload: EcacProxyCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    repo = EcacRepository(db)
    service = EcacService(repo)
    return await service.create_proxy(payload, _tenant_id(current_user))

@router.get("/proxies/expiring", response_model=List[EcacProxyResponse])
async def list_expiring_proxies(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    repo = EcacRepository(db)
    service = EcacService(repo)
    return await service.list_expiring_proxies(_tenant_id(current_user))

@router.get("/clients-without-proxy", response_model=List[AccountingClientResponse])
async def list_clients_without_proxy(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    repo = EcacRepository(db)
    service = EcacService(repo)
    return await service.list_clients_without_proxy(_tenant_id(current_user))

@router.get("/proxies/{id}", response_model=EcacProxyResponse)
async def get_proxy(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    repo = EcacRepository(db)
    proxy = await repo.get_proxy_by_id(id, _tenant_id(current_user))
    if not proxy:
        raise HTTPException(status_code=404, detail="Procuração não encontrada.")
    return proxy

@router.put("/proxies/{id}", response_model=EcacProxyResponse)
async def update_proxy(
    id: uuid.UUID,
    payload: EcacProxyUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    repo = EcacRepository(db)
    proxy = await repo.get_proxy_by_id(id, _tenant_id(current_user))
    if not proxy:
        raise HTTPException(status_code=404, detail="Procuração não encontrada.")

    # Revogação é terminal: revogar de novo é idempotente; nada mais muda a procuração.
    if proxy.status == "revogada":
        changes = payload.model_dump(exclude_unset=True)
        if changes and changes != {"status": "revogada"}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Procuração revogada não pode ser alterada. Cadastre uma nova.",
            )
        return proxy

    for field, val in payload.model_dump(exclude_unset=True).items():
        setattr(proxy, field, val)
        
    return await repo.update_proxy(proxy)

@router.get("/fiscal-situation/{client_id}", response_model=EcacFiscalSituationResponse)
async def get_fiscal_situation(
    client_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    repo = EcacRepository(db)
    service = EcacService(repo)
    situation = await service.get_fiscal_situation(client_id, _tenant_id(current_user))
    if not situation:
        raise HTTPException(status_code=404, detail="A situação fiscal deste cliente ainda não foi consultada. Peça uma consulta primeiro.")
    return situation

@router.post("/fiscal-situation/{client_id}/refresh", response_model=dict)
async def refresh_fiscal_situation(
    client_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    repo = EcacRepository(db)
    
    # Check client exists first
    result = await db.execute(
        select(AccountingClient).where(
            AccountingClient.id == client_id,
            AccountingClient.tenant_id == _tenant_id(current_user)
        )
    )
    cliente = result.scalar_one_or_none()
    if not cliente:
        raise HTTPException(status_code=404, detail="Cliente não encontrado neste escritório.")
    if not cliente.document:
        raise HTTPException(status_code=400, detail="Este cliente não tem CPF ou CNPJ cadastrado.")

    # Valida o provider antes de enfileirar: em produção com mock, 503 sem gravar.
    try:
        nome = checar_provider()
        if nome == "integra_contador":
            # Sem credenciais o pedido nem entra na fila (503 com o que falta).
            await serpro_credenciais.carregar_config(db, _tenant_id(current_user))
    except (EcacProviderNotConfiguredError, serpro_credenciais.SerproNaoConfigurado) as exc:
        logger.warning("ecac_indisponivel tenant=%s", _tenant_id(current_user))
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=exc.mensagem)
    except (cofre.CofreIndisponivel, cofre.CertificadoIndisponivel) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=serpro_credenciais.mensagem_de_erro_do_cofre(exc),
        )

    await enfileirar_sitfis(db, client_id, _tenant_id(current_user))
    await db.commit()
    job_queue.kick()
    return {"status": "queued", "message": "Consulta da situação fiscal pedida. O resultado aparece em instantes."}


@router.get("/fiscal-situation/{client_id}/relatorio")
async def baixar_relatorio_sitfis(
    client_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """PDF oficial do SITFIS da última consulta deste cliente."""
    import base64

    service = EcacService(EcacRepository(db))
    situation = await service.get_fiscal_situation(client_id, _tenant_id(current_user))
    pdf_b64 = (situation.raw_response or {}).get("relatorio_pdf_base64") if situation else None
    if not pdf_b64:
        raise HTTPException(status_code=404, detail="Não há relatório da Receita para este cliente.")
    try:
        pdf = base64.b64decode(pdf_b64)
    except (ValueError, TypeError):
        raise HTTPException(status_code=404, detail="Não há relatório da Receita para este cliente.")
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="situacao-fiscal-{client_id}.pdf"',
            "Cache-Control": "no-store",
        },
    )


# ── Credenciais do SERPRO do escritório (ECAC-02) ───────────────────────────

def _exigir_gestor(user: User) -> None:
    if not user.is_admin_or_owner():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Só o responsável ou um administrador do escritório pode fazer isso.",
        )


async def _resumo(db: AsyncSession, tenant_id: uuid.UUID) -> SerproCredencialResumo:
    r = await serpro_credenciais.resumo(db, tenant_id)
    return SerproCredencialResumo(**r.__dict__)


@router.get("/serpro/credenciais", response_model=SerproCredencialResumo)
async def ver_credenciais_serpro(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _exigir_gestor(current_user)
    return await _resumo(db, _tenant_id(current_user))


@router.put("/serpro/credenciais", response_model=SerproCredencialResumo)
async def salvar_credenciais_serpro(
    payload: SerproCredencialEntrada,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.core.audit import audit_log

    _exigir_gestor(current_user)
    tenant_id = _tenant_id(current_user)
    try:
        await serpro_credenciais.salvar(
            db,
            tenant_id,
            consumer_key=payload.consumer_key,
            consumer_secret=payload.consumer_secret,
            certificado_id=payload.certificado_id,
            contratante_cnpj=payload.contratante_cnpj,
            autor_pedido_cnpj=payload.autor_pedido_cnpj,
            user_id=current_user.id,
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="Certificado não encontrado.")
    except serpro_credenciais.ErroCredencial as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.mensagem)
    except cofre.CofreIndisponivel:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=serpro_credenciais.COFRE_INDISPONIVEL
        )
    await db.commit()
    await audit_log(
        action="serpro.credenciais_salvas",
        tenant_id=str(tenant_id),
        details={"certificado_id": str(payload.certificado_id), "user_id": str(current_user.id)},
    )
    return await _resumo(db, tenant_id)


@router.delete("/serpro/credenciais", status_code=status.HTTP_204_NO_CONTENT)
async def apagar_credenciais_serpro(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.core.audit import audit_log

    _exigir_gestor(current_user)
    tenant_id = _tenant_id(current_user)
    if not await serpro_credenciais.apagar(db, tenant_id):
        raise HTTPException(status_code=404, detail="Não há credenciais do SERPRO cadastradas.")
    await db.commit()
    await audit_log(
        action="serpro.credenciais_apagadas", tenant_id=str(tenant_id), details={"user_id": str(current_user.id)}
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/serpro/credenciais/testar", response_model=SerproTesteResultado)
async def testar_credenciais_serpro(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Pede um token ao SERPRO com as credenciais e o certificado do escritório."""
    from datetime import datetime, timezone

    from app.domain.ecac.integrations.serpro_cliente import ErroSerpro, SerproCliente

    _exigir_gestor(current_user)
    tenant_id = _tenant_id(current_user)
    cred = await serpro_credenciais.obter(db, tenant_id)
    if cred is None:
        raise HTTPException(status_code=404, detail="Não há credenciais do SERPRO cadastradas.")
    ok = False
    try:
        config = await serpro_credenciais.carregar_config(db, tenant_id)
        async with SerproCliente(config) as serpro:
            await serpro.autenticar()
        ok = True
        mensagem = "O SERPRO aceitou as credenciais e o certificado do escritório."
        if config.simulado:
            mensagem = "Ambiente de demonstração do SERPRO ativo: as credenciais reais não foram testadas."
            ok = False
    except ErroSerpro as exc:
        mensagem = exc.mensagem
    except serpro_credenciais.SerproNaoConfigurado as exc:
        mensagem = exc.mensagem
    except (cofre.CofreIndisponivel, cofre.CertificadoIndisponivel) as exc:
        mensagem = serpro_credenciais.mensagem_de_erro_do_cofre(exc)
    if not config_simulada_ativa():
        cred.ultimo_teste_em = datetime.now(timezone.utc)
        cred.ultimo_teste_ok = ok
        await db.commit()
    return SerproTesteResultado(ok=ok, mensagem=mensagem)


def config_simulada_ativa() -> bool:
    return serpro_credenciais.ambiente_trial_ativo()
