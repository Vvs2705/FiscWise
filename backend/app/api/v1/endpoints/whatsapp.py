"""
WhatsApp Business API Router for FiscWise.
Provides access to unified messaging threads, inboxes, webhook triggers,
client isolation, and converting messages to tasks.
"""

import hmac
import uuid
from datetime import date
from typing import Optional, List
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status, BackgroundTasks
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import executar_sem_escritorio, get_current_user, get_db
from app.core.pagination import Page, page_params, paginate
from app.models.user import User, UserRole
from app.models.audit import AuditEvent
from app.models.whatsapp import (
    CONEXAO_CONECTADA,
    CONEXAO_DESCONECTADA,
    WhatsAppConnection,
    WhatsAppInbox,
    WhatsAppMessage,
)
from app.services import whatsapp_meta, whatsapp_service
from app.schemas.whatsapp import (
    ConectarWhatsAppRequest,
    ConexaoWhatsAppOut,
    SendTemplateRequest,
    SendWhatsAppRequest,
    LinkInboxRequest,
    ConvertTaskRequest,
    WhatsAppWebhookPayload,
    WhatsAppMessageOut,
    WhatsAppInboxOut,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/whatsapp", tags=["WhatsApp Inbox"])


# ─── Apoio ────────────────────────────────────────────────────────────────────

async def _envio_real(db: AsyncSession, tenant_id: uuid.UUID) -> bool:
    """Envio chega ao cliente só com o WhatsApp oficial ligado e o número conectado."""
    if not whatsapp_meta.provider_ativo():
        return False
    return await whatsapp_service.conexao_do_escritorio(db, tenant_id) is not None


def _inbox_out(i: WhatsAppInbox, simulado: bool) -> WhatsAppInboxOut:
    return WhatsAppInboxOut(
        id=i.id,
        tenant_id=i.tenant_id,
        client_id=i.client_id,
        phone_number=i.phone_number,
        customer_name=i.customer_name,
        last_message_at=i.last_message_at,
        last_message_preview=i.last_message_preview,
        unread_count=i.unread_count,
        status=i.status,
        created_at=i.created_at,
        updated_at=i.updated_at,
        simulated=simulado,
        janela_aberta=whatsapp_meta.janela_aberta(i.last_inbound_at),
        last_inbound_at=i.last_inbound_at,
    )


def _message_out(m: WhatsAppMessage) -> WhatsAppMessageOut:
    return WhatsAppMessageOut(
        id=m.id,
        tenant_id=m.tenant_id,
        inbox_id=m.inbox_id,
        direction=m.direction,
        sender_name=m.sender_name,
        sender_phone=m.sender_phone,
        message_type=m.message_type,
        body=m.body,
        media_url=m.media_url,
        external_message_id=m.external_message_id,
        error_message=m.error_message,
        status=m.status,
        created_at=m.created_at,
    )


async def _inbox_do_escritorio(db: AsyncSession, inbox_id: uuid.UUID, tenant_id: uuid.UUID) -> WhatsAppInbox:
    res = await db.execute(
        select(WhatsAppInbox).where((WhatsAppInbox.id == inbox_id) & (WhatsAppInbox.tenant_id == tenant_id))
    )
    inbox = res.scalar_one_or_none()
    if not inbox:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversa não encontrada")
    return inbox


def _so_dono_ou_admin(user: User, acao: str) -> None:
    if user.role not in (UserRole.OWNER, UserRole.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Só o dono ou um administrador do escritório pode {acao}.",
        )


_FORA_DA_JANELA = (
    "Passaram mais de 24 horas desde a última mensagem do cliente. "
    "Pela regra da Meta, agora só dá para enviar um modelo aprovado."
)
_NAO_CONECTADO = "Conecte o número de WhatsApp do escritório antes de enviar mensagens."


# ─── Endpoints ────────────────────────────────────────────────────────────────

@router.get("/inboxes", response_model=List[WhatsAppInboxOut])
async def list_inboxes(
    client_id: Optional[uuid.UUID] = Query(default=None),
    status_filter: Optional[str] = Query(default="active", alias="status"),
    page: Page = Depends(page_params),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> List[WhatsAppInboxOut]:
    """
    Lista as conversas (inboxes) de WhatsApp correspondentes ao tenant do usuário autenticado.
    Suporta filtragem por cliente ou status (active, archived).
    """
    stmt = (
        select(WhatsAppInbox)
        .where(
            (WhatsAppInbox.tenant_id == current_user.tenant_id) &
            (WhatsAppInbox.status == status_filter)
        )
        .order_by(desc(WhatsAppInbox.last_message_at), WhatsAppInbox.id)
    )

    if client_id:
        stmt = stmt.where(WhatsAppInbox.client_id == client_id)

    inboxes = await paginate(db, stmt, page)

    simulado = not await _envio_real(db, current_user.tenant_id)
    return [_inbox_out(i, simulado) for i in inboxes]


@router.get("/inboxes/{inbox_id}/messages", response_model=List[WhatsAppMessageOut])
async def list_messages(
    inbox_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> List[WhatsAppMessageOut]:
    """
    Retorna o histórico de mensagens de uma conversa específica do WhatsApp.
    Zera o contador de mensagens não lidas ao consultar.
    """
    # 1. Verifica se a conversa pertence ao tenant do usuário
    stmt_inbox = select(WhatsAppInbox).where(
        (WhatsAppInbox.id == inbox_id) &
        (WhatsAppInbox.tenant_id == current_user.tenant_id)
    )
    res_inbox = await db.execute(stmt_inbox)
    inbox = res_inbox.scalar_one_or_none()

    if not inbox:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversa não encontrada",
        )

    # 2. Zera mensagens não lidas
    if inbox.unread_count > 0:
        inbox.unread_count = 0
        await db.commit()

    # 3. Busca histórico de mensagens
    stmt_msg = (
        select(WhatsAppMessage)
        .where(
            (WhatsAppMessage.inbox_id == inbox_id) &
            (WhatsAppMessage.tenant_id == current_user.tenant_id)
        )
        .order_by(desc(WhatsAppMessage.created_at))
        .limit(limit)
    )
    result_msg = await db.execute(stmt_msg)
    messages = result_msg.scalars().all()

    # Retorna em ordem cronológica (mais antiga para mais recente)
    messages.reverse()

    return [
        WhatsAppMessageOut(
            id=m.id,
            tenant_id=m.tenant_id,
            inbox_id=m.inbox_id,
            direction=m.direction,
            sender_name=m.sender_name,
            sender_phone=m.sender_phone,
            message_type=m.message_type,
            body=m.body,
            media_url=m.media_url,
            external_message_id=m.external_message_id,
            error_message=m.error_message,
            status=m.status,
            created_at=m.created_at,
        )
        for m in messages
    ]


@router.post("/inboxes/{inbox_id}/send", response_model=WhatsAppMessageOut)
async def send_message(
    inbox_id: uuid.UUID,
    req: SendWhatsAppRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WhatsAppMessageOut:
    """
    Envia uma mensagem de WhatsApp para o cliente correspondente à conversa.
    Simula o envio externo e insere no banco.
    """
    # 1. Verifica se a conversa pertence ao tenant do usuário
    stmt_inbox = select(WhatsAppInbox).where(
        (WhatsAppInbox.id == inbox_id) &
        (WhatsAppInbox.tenant_id == current_user.tenant_id)
    )
    res_inbox = await db.execute(stmt_inbox)
    inbox = res_inbox.scalar_one_or_none()

    if not inbox:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversa não encontrada",
        )

    # 2. Executa o envio através do serviço (Cloud API da Meta, quando ligada)
    try:
        message = await whatsapp_service.send_whatsapp_message(
            db=db,
            tenant_id=current_user.tenant_id,
            phone_number=inbox.phone_number,
            body=req.body,
            media_url=req.media_url,
            message_type=req.message_type
        )
    except whatsapp_service.ForaDaJanela:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_FORA_DA_JANELA)
    except whatsapp_service.WhatsAppNaoConectado:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_NAO_CONECTADO)

    return WhatsAppMessageOut(
        id=message.id,
        tenant_id=message.tenant_id,
        inbox_id=message.inbox_id,
        direction=message.direction,
        sender_name=message.sender_name,
        sender_phone=message.sender_phone,
        message_type=message.message_type,
        body=message.body,
        media_url=message.media_url,
        external_message_id=message.external_message_id,
        error_message=message.error_message,
        status=message.status,
        created_at=message.created_at,
    )


@router.post("/inboxes/{inbox_id}/link", response_model=WhatsAppInboxOut)
async def link_inbox_client(
    inbox_id: uuid.UUID,
    req: LinkInboxRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WhatsAppInboxOut:
    """
    Associa ou desassocia uma conversa de WhatsApp a um cliente contábil específico (AccountingClient).
    """
    try:
        inbox = await whatsapp_service.link_inbox_to_client(
            db=db,
            tenant_id=current_user.tenant_id,
            inbox_id=inbox_id,
            client_id=req.client_id
        )
    except ValueError as e:
        logger.info("whatsapp_vinculo_recusado conversa=%s: %s", inbox_id, e)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Conversa ou cliente não encontrado neste escritório.",
        )

    return _inbox_out(inbox, not await _envio_real(db, current_user.tenant_id))


@router.post("/messages/{message_id}/convert-task")
async def convert_to_task(
    message_id: uuid.UUID,
    req: ConvertTaskRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Converte uma mensagem recebida em uma nova tarefa (DeadlineItem) vinculada ao cliente.
    A conversa correspondente precisa estar vinculada a um cliente.
    """
    try:
        task = await whatsapp_service.convert_message_to_task(
            db=db,
            tenant_id=current_user.tenant_id,
            message_id=message_id,
            title=req.title,
            due_date=req.due_date,
            priority=req.priority
        )
    except ValueError as e:
        logger.info("whatsapp_tarefa_recusada mensagem=%s: %s", message_id, e)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Não foi possível criar a tarefa: a mensagem não existe ou a conversa "
                "ainda não está ligada a um cliente."
            ),
        )

    return {
        "status": "success",
        "message": "Mensagem convertida em tarefa com sucesso",
        "task_id": str(task.id),
        "title": task.title,
        "due_date": task.due_date.isoformat(),
    }


@router.get("/webhook-secret")
async def get_webhook_secret(current_user: User = Depends(get_current_user)):
    """Segredo do webhook de entrada do PRÓPRIO escritório, para configurar no
    provedor (header X-Webhook-Secret). Só dono ou administrador."""
    if current_user.role not in (UserRole.OWNER, UserRole.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Só o dono ou um administrador do escritório vê o segredo do webhook.",
        )
    secret = whatsapp_service.webhook_secret_for_tenant(current_user.tenant_id)
    if not secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Webhook do WhatsApp ainda não configurado neste ambiente.",
        )
    return {
        "path": f"/api/v1/whatsapp/webhooks/{current_user.tenant_id}",
        "header": "X-Webhook-Secret",
        "secret": secret,
    }


@router.post("/inboxes/{inbox_id}/send-template", response_model=WhatsAppMessageOut)
async def send_template(
    inbox_id: uuid.UUID,
    req: SendTemplateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WhatsAppMessageOut:
    """Envia um modelo aprovado pela Meta (vale também fora da janela de 24 h)."""
    inbox = await _inbox_do_escritorio(db, inbox_id, current_user.tenant_id)
    try:
        message = await whatsapp_service.send_template_message(
            db, current_user.tenant_id, inbox, req.nome, req.idioma, req.parametros
        )
    except whatsapp_service.WhatsAppNaoConectado:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_NAO_CONECTADO)
    return _message_out(message)


# ─── Conexão do número oficial (Embedded Signup, WPP-02) ──────────────────────

def _conexao_out(conexao: Optional[WhatsAppConnection], pin_gerado: Optional[str] = None) -> ConexaoWhatsAppOut:
    publica = whatsapp_meta.config_publica()
    ligada = conexao is not None and conexao.status == CONEXAO_CONECTADA
    return ConexaoWhatsAppOut(
        provider="meta_cloud" if whatsapp_meta.provider_ativo() else "simulado",
        habilitado=publica["habilitado"],
        app_id=publica["app_id"],
        config_id=publica["config_id"],
        graph_api_version=publica["graph_api_version"],
        conectado=ligada,
        status=conexao.status if conexao else None,
        display_phone_number=conexao.display_phone_number if conexao else None,
        verified_name=conexao.verified_name if conexao else None,
        connected_at=conexao.connected_at if conexao else None,
        pin_gerado=pin_gerado,
    )


@router.get("/conexao", response_model=ConexaoWhatsAppOut)
async def get_conexao(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConexaoWhatsAppOut:
    """Situação do número oficial do escritório e o que o navegador precisa
    para abrir o Embedded Signup (ID do app e da configuração, que são públicos).
    O token da Meta nunca sai pela API."""
    conexao = await whatsapp_service.conexao_do_escritorio(db, current_user.tenant_id, so_ativa=False)
    return _conexao_out(conexao)


@router.post("/conexao", response_model=ConexaoWhatsAppOut)
async def conectar(
    req: ConectarWhatsAppRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConexaoWhatsAppOut:
    """Fecha o Embedded Signup no servidor: troca o código pelo token de
    negócio, inscreve o app nos webhooks da conta do escritório (WABA) e
    registra o número. Só dono ou administrador."""
    import secrets as _secrets
    from datetime import datetime, timezone

    from app.core import campo_cifrado

    _so_dono_ou_admin(current_user, "conectar o WhatsApp")
    if not whatsapp_meta.config_publica()["habilitado"]:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="O WhatsApp oficial ainda não está liberado neste ambiente.",
        )
    tenant_id = current_user.tenant_id

    em_uso = await executar_sem_escritorio(
        db,
        select(WhatsAppConnection.id).where(
            (WhatsAppConnection.phone_number_id == req.phone_number_id)
            & (WhatsAppConnection.tenant_id != tenant_id)
        ),
    )
    if em_uso.first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Este número já está conectado a outro escritório.",
        )

    pin = req.pin or f"{_secrets.randbelow(10**6):06d}"
    try:
        token = await whatsapp_meta.trocar_codigo_por_token(req.code)
        await whatsapp_meta.inscrever_app_na_waba(req.waba_id, token)
        await whatsapp_meta.registrar_numero(req.phone_number_id, pin, token)
        try:
            dados = await whatsapp_meta.dados_do_numero(req.phone_number_id, token)
        except whatsapp_meta.MetaErro:
            dados = {}
    except whatsapp_meta.MetaIndisponivel:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="O WhatsApp oficial ainda não está liberado neste ambiente.",
        )
    except whatsapp_meta.MetaErro as erro:
        logger.info("whatsapp_conexao_recusada tenant=%s codigo=%s", tenant_id, erro.codigo)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=erro.mensagem)

    cifrado = campo_cifrado.cifrar(token, contexto=whatsapp_service.contexto_token(tenant_id))
    conexao = await whatsapp_service.conexao_do_escritorio(db, tenant_id, so_ativa=False)
    if conexao is None:
        conexao = WhatsAppConnection(id=uuid.uuid4(), tenant_id=tenant_id)
        db.add(conexao)
    conexao.waba_id = req.waba_id
    conexao.phone_number_id = req.phone_number_id
    conexao.business_id = req.business_id
    conexao.display_phone_number = (dados.get("display_phone_number") or None)
    conexao.verified_name = (dados.get("verified_name") or None)
    conexao.access_token_cifrado = cifrado
    conexao.status = CONEXAO_CONECTADA
    conexao.connected_by = current_user.id
    conexao.connected_at = datetime.now(timezone.utc)
    conexao.last_error = None
    db.add(AuditEvent(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        actor_user_id=current_user.id,
        action="whatsapp.conectado",
        entity_type="whatsapp_connection",
        entity_id=conexao.id,
        after_data={"waba_id": req.waba_id, "phone_number_id": req.phone_number_id},
    ))
    await db.commit()
    await db.refresh(conexao)
    return _conexao_out(conexao, pin_gerado=None if req.pin else pin)


@router.delete("/conexao", response_model=ConexaoWhatsAppOut)
async def desconectar(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConexaoWhatsAppOut:
    """Desliga o número do escritório no FiscWise: tira a inscrição do app nos
    webhooks da conta (quando a Meta aceita) e apaga o token guardado. O número
    continua do escritório na Meta."""
    _so_dono_ou_admin(current_user, "desconectar o WhatsApp")
    conexao = await whatsapp_service.conexao_do_escritorio(db, current_user.tenant_id, so_ativa=False)
    if conexao is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Nenhum número conectado.")
    token = None
    try:
        token = whatsapp_service.token_da_conexao(conexao)
    except Exception:  # noqa: BLE001 — token ilegível: desconecta mesmo assim
        token = None
    if token:
        try:
            await whatsapp_meta.desinscrever_app_da_waba(conexao.waba_id, token)
        except whatsapp_meta.MetaErro as erro:
            logger.info("whatsapp_desinscricao_falhou tenant=%s codigo=%s", current_user.tenant_id, erro.codigo)
    conexao.status = CONEXAO_DESCONECTADA
    conexao.access_token_cifrado = None
    db.add(AuditEvent(
        id=uuid.uuid4(),
        tenant_id=current_user.tenant_id,
        actor_user_id=current_user.id,
        action="whatsapp.desconectado",
        entity_type="whatsapp_connection",
        entity_id=conexao.id,
        after_data={"phone_number_id": conexao.phone_number_id},
    ))
    await db.commit()
    await db.refresh(conexao)
    return _conexao_out(conexao)


# ─── Webhook oficial da Meta (WPP-01) ─────────────────────────────────────────
# Um endereço só para todos os escritórios: a Meta assina cada POST com o
# segredo do app (X-Hub-Signature-256) e o escritório é achado pelo
# phone_number_id do número conectado. Precisa vir ANTES de /webhooks/{tenant_id}.

@router.get("/webhooks/meta")
async def verificar_webhook_meta(
    hub_mode: Optional[str] = Query(default=None, alias="hub.mode"),
    hub_verify_token: Optional[str] = Query(default=None, alias="hub.verify_token"),
    hub_challenge: Optional[str] = Query(default=None, alias="hub.challenge"),
):
    """Verificação do endereço feita pela Meta ao cadastrar o webhook no app."""
    esperado = settings.META_WEBHOOK_VERIFY_TOKEN
    if not esperado:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Webhook não configurado")
    if (
        hub_mode != "subscribe"
        or not hub_verify_token
        or not hmac.compare_digest(hub_verify_token, esperado)
        or not hub_challenge
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Verificação do webhook recusada")
    return Response(content=hub_challenge[:256], media_type="text/plain")


@router.post("/webhooks/meta")
async def receber_webhook_meta(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_hub_signature_256: Optional[str] = Header(default=None),
):
    """Mensagens e status de entrega vindos da Meta. Fail-closed: sem o segredo
    do app configurado, nada é aceito; assinatura errada responde 401."""
    import json as _json

    segredo = settings.META_APP_SECRET
    if not segredo:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Webhook não configurado")
    corpo = await request.body()
    if not whatsapp_meta.assinatura_valida(corpo, x_hub_signature_256, segredo):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Assinatura do webhook inválida")
    try:
        payload = _json.loads(corpo or b"{}")
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Corpo do webhook inválido")
    contagem = await whatsapp_service.process_meta_webhook(db, payload)
    logger.info(
        "whatsapp_meta_webhook mensagens=%s status=%s ignoradas=%s",
        contagem["mensagens"], contagem["status"], contagem["ignoradas"],
    )
    return {"status": "ok"}


@router.post("/webhooks/{tenant_id}")
async def receive_incoming_webhook(
    tenant_id: uuid.UUID,
    payload: WhatsAppWebhookPayload,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    x_webhook_secret: Optional[str] = Header(default=None),
):
    """
    Endpoint público (excluído do middleware de Tenant e Auth) para receber
    mensagens enviadas por clientes via Evolution API / Zapi.
    
    Identifica o tenant pelo path parameter '{tenant_id}'. Exige o header
    X-Webhook-Secret igual ao segredo DESTE escritório (HMAC do segredo-mestre
    WHATSAPP_WEBHOOK_SECRET com o tenant_id; ver GET /whatsapp/webhook-secret).
    Fail-closed fora de dev. O telefone do remetente não vai para o log (LGPD).
    """
    if whatsapp_meta.provider_ativo():
        # Com o WhatsApp oficial ligado, mensagem só entra pelo webhook da Meta
        # (assinado com o segredo do app). Este endereço é do modo simulado.
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Este endereço foi substituído pelo webhook oficial da Meta.",
        )
    secret = whatsapp_service.webhook_secret_for_tenant(tenant_id)
    if secret:
        if not x_webhook_secret or not hmac.compare_digest(x_webhook_secret, secret):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Segredo do webhook inválido")
    elif settings.ENVIRONMENT in ("production", "prod", "staging"):
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Webhook não configurado")
    logger.info("WhatsApp webhook recebido: tenant=%s tipo=%s", tenant_id, payload.message_type)
    
    try:
        # Set the current tenant ID in session if DB session has set_context helper
        from app.core.deps import _set_current_tenant_context
        await _set_current_tenant_context(db, tenant_id)
    except Exception:
        pass  # ignore if not running with context helper / SQLite

    message = await whatsapp_service.process_incoming_webhook(
        db=db,
        tenant_id=tenant_id,
        sender_phone=payload.sender_phone,
        sender_name=payload.sender_name,
        body=payload.body,
        message_type=payload.message_type,
        media_url=payload.media_url,
        external_message_id=payload.external_message_id,
        background_tasks=background_tasks
    )

    return {
        "status": "received",
        "message_id": str(message.id),
        "inbox_id": str(message.inbox_id),
    }
