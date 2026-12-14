"""
WhatsApp Service for FiscWise.
Handles message sending, receiving (webhooks), linking to clients,
automated document collection, and converting messages to tasks.
"""

import hashlib
import hmac
import uuid
import logging
from datetime import datetime, date, timezone
from typing import Optional, Dict, Any, List

from fastapi import BackgroundTasks
from sqlalchemy import select, or_, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.whatsapp import WhatsAppInbox, WhatsAppMessage
from app.models.operations import AccountingClient, ClientDocument, DeadlineItem
from app.models.audit import AuditEvent

from app.core.integration_mode import is_production_like

logger = logging.getLogger(__name__)


def webhook_secret_for_tenant(tenant_id: uuid.UUID | str) -> Optional[str]:
    """Segredo do webhook de entrada de UM escritório (SEG-04).

    HMAC-SHA256 do segredo-mestre (WHATSAPP_WEBHOOK_SECRET) com o id do
    escritório: o segredo que vazar na configuração do provedor de um
    escritório não serve para injetar mensagens em outro. None quando o
    segredo-mestre não está configurado.
    """
    from app.core.config import settings

    master = settings.WHATSAPP_WEBHOOK_SECRET
    if not master:
        return None
    msg = f"whatsapp-webhook:v1:{tenant_id}".encode()
    return hmac.new(master.encode(), msg, hashlib.sha256).hexdigest()


def _normalize_phone(phone: str) -> str:
    """Normalize phone number to digits only, keeping last 8/9 digits for fuzzy match."""
    if not phone:
        return ""
    digits = "".join(filter(str.isdigit, phone))
    return digits


async def _find_client_by_phone(db: AsyncSession, tenant_id: uuid.UUID, phone: str) -> Optional[AccountingClient]:
    """
    Find accounting client by matching their phone or responsible phone.
    Performs a normalization match.
    """
    normalized_input = _normalize_phone(phone)
    if not normalized_input:
        return None

    # Retrieve all active clients of the tenant to do normalisation matching
    stmt = select(AccountingClient).where(
        (AccountingClient.tenant_id == tenant_id) &
        (AccountingClient.status == "active")
    )
    result = await db.execute(stmt)
    clients = result.scalars().all()

    for client in clients:
        client_phone = _normalize_phone(client.phone or "")
        resp_phone = _normalize_phone(client.responsible_phone or "")
        
        # Match if either phone ends with or matches the input phone suffix (at least 8 digits)
        if len(normalized_input) >= 8:
            suffix = normalized_input[-8:]
            if (client_phone and client_phone.endswith(suffix)) or (resp_phone and resp_phone.endswith(suffix)):
                return client
                
    return None


async def send_whatsapp_message(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    phone_number: str,
    body: str,
    media_url: Optional[str] = None,
    message_type: str = "text",
) -> WhatsAppMessage:
    """
    Sends a WhatsApp message (outbound).
    Creates an inbox if it does not exist.
    """
    # 1. Normalise remote phone
    norm_phone = _normalize_phone(phone_number)
    
    # 2. Get or create inbox
    stmt = select(WhatsAppInbox).where(
        (WhatsAppInbox.tenant_id == tenant_id) &
        (WhatsAppInbox.phone_number == phone_number)
    )
    result = await db.execute(stmt)
    inbox = result.scalar_one_or_none()

    if not inbox:
        # Try to link to a client
        client = await _find_client_by_phone(db, tenant_id, phone_number)
        inbox = WhatsAppInbox(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            client_id=client.id if client else None,
            phone_number=phone_number,
            customer_name=client.name if client else f"Contato +{norm_phone}",
            unread_count=0,
            status="active"
        )
        db.add(inbox)
        await db.flush()

    # 3. WhatsApp oficial (WPP-01): com WHATSAPP_PROVIDER=meta_cloud e o número
    # do escritório conectado, o envio vai pela Cloud API da Meta.
    from app.services import whatsapp_meta

    if whatsapp_meta.provider_ativo():
        return await _enviar_pela_meta(
            db, tenant_id, inbox, body=body, media_url=media_url, message_type=message_type
        )

    # Sem provedor (modo "simulado"). Nunca marcar como "sent": em dev/test
    # fica "simulated"; em produção/staging fica "failed" com
    # error_message="provider_not_configured". O corpo não é logado (PII).
    production = is_production_like()
    logger.info(
        "WhatsApp outbound não enviado (sem provedor): tenant=%s inbox=%s status=%s",
        tenant_id, inbox.id, "failed" if production else "simulated",
    )

    # 4. Create outbound message
    message = WhatsAppMessage(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        inbox_id=inbox.id,
        direction="outbound",
        sender_name="FiscWise Assistant",
        sender_phone=None,
        message_type=message_type,
        body=body,
        media_url=media_url,
        external_message_id=None,
        status="failed" if production else "simulated",
        error_message="provider_not_configured" if production else None,
    )
    db.add(message)

    # 5. Update inbox metadata
    inbox.last_message_at = func.now()
    inbox.last_message_preview = body if body else "Arquivo enviado"
    
    await db.commit()
    await db.refresh(message)
    return message


async def process_incoming_webhook(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    sender_phone: str,
    sender_name: str,
    body: str,
    message_type: str = "text",
    media_url: Optional[str] = None,
    external_message_id: Optional[str] = None,
    background_tasks: Optional[BackgroundTasks] = None,
) -> WhatsAppMessage:
    """
    Processes incoming messages from Evolution API/Zapi webhook.
    Auto-links to client and collects documents automatically if media is sent.
    """
    # 1. Get or create inbox
    stmt = select(WhatsAppInbox).where(
        (WhatsAppInbox.tenant_id == tenant_id) &
        (WhatsAppInbox.phone_number == sender_phone)
    )
    result = await db.execute(stmt)
    inbox = result.scalar_one_or_none()

    client = None
    if not inbox:
        # Match client
        client = await _find_client_by_phone(db, tenant_id, sender_phone)
        inbox = WhatsAppInbox(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            client_id=client.id if client else None,
            phone_number=sender_phone,
            customer_name=sender_name or (client.name if client else f"Contato +{_normalize_phone(sender_phone)}"),
            unread_count=0,
            status="active"
        )
        db.add(inbox)
        await db.flush()
    else:
        # If client not linked, try matching again in case a new client was registered
        if not inbox.client_id:
            client = await _find_client_by_phone(db, tenant_id, sender_phone)
            if client:
                inbox.client_id = client.id
                inbox.customer_name = client.name
        else:
            stmt_client = select(AccountingClient).where(AccountingClient.id == inbox.client_id)
            client_res = await db.execute(stmt_client)
            client = client_res.scalar_one_or_none()

    # 2. Register incoming message
    message = WhatsAppMessage(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        inbox_id=inbox.id,
        direction="inbound",
        sender_name=sender_name,
        sender_phone=sender_phone,
        message_type=message_type,
        body=body,
        media_url=media_url,
        external_message_id=external_message_id or f"inbound-msg-{uuid.uuid4()}",
        status="delivered"
    )
    db.add(message)

    # 3. Update inbox preview & unread count
    inbox.last_message_at = func.now()
    inbox.last_inbound_at = func.now()
    inbox.last_message_preview = body if body else "Arquivo recebido"
    inbox.unread_count += 1

    # 4. Automated Document Collection:
    # If media file is received and the inbox is linked to a client
    # Acima do limite de documentos por cliente do plano, o arquivo fica só na
    # conversa (a mensagem é gravada acima) e não vira documento do cliente.
    if (
        message_type in ("document", "image")
        and media_url
        and inbox.client_id
        and await _document_limit_ok(db, tenant_id, inbox.client_id)
    ):
        doc_name = body or f"Doc WhatsApp - {datetime.now().strftime('%Y%m%d_%H%M%S')}"
        # Suffix handling
        if message_type == "document" and not doc_name.lower().endswith((".pdf", ".xlsx", ".docx", ".xml")):
            doc_name += ".pdf"
        elif message_type == "image" and not doc_name.lower().endswith((".jpg", ".jpeg", ".png")):
            doc_name += ".png"

        # Create ClientDocument. A mídia ainda está no provedor: o arquivo só
        # passa a ser nosso depois de baixado e salvo no storage (ver
        # ingest_whatsapp_media); até lá file_url guarda a URL de origem.
        from app.core import storage as _storage

        can_ingest = bool(background_tasks) and _storage._storage_configured()
        document = ClientDocument(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            client_id=inbox.client_id,
            name=doc_name,
            document_type="other",
            status="available",
            file_url=media_url,
            parse_status="processing" if can_ingest else "skipped",
            parse_error=None if can_ingest else MEDIA_SKIP_NO_STORAGE,
        )
        db.add(document)
        await db.flush()

        logger.info(
            "Documento coletado do WhatsApp: doc=%s cliente=%s", document.id, inbox.client_id
        )

        if can_ingest:
            background_tasks.add_task(
                ingest_whatsapp_media,
                document_id=document.id,
                media_url=media_url,
                tenant_id=tenant_id,
            )

    await db.commit()
    await db.refresh(message)
    return message


async def _document_limit_ok(db: AsyncSession, tenant_id: uuid.UUID, client_id: uuid.UUID) -> bool:
    from fastapi import HTTPException

    from app.core.plan_access import ensure_can_add_document

    try:
        await ensure_can_add_document(db, tenant_id, client_id)
    except HTTPException as exc:
        logger.warning(
            "WhatsApp: arquivo não virou documento do cliente %s (%s)", client_id, exc.detail
        )
        return False
    return True


async def link_inbox_to_client(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    inbox_id: uuid.UUID,
    client_id: Optional[uuid.UUID],
) -> WhatsAppInbox:
    """Links/unlinks a WhatsAppInbox thread to an AccountingClient."""
    stmt = select(WhatsAppInbox).where(
        (WhatsAppInbox.id == inbox_id) &
        (WhatsAppInbox.tenant_id == tenant_id)
    )
    result = await db.execute(stmt)
    inbox = result.scalar_one_or_none()

    if not inbox:
        raise ValueError("Conversa não encontrada")

    if client_id:
        # Verify client exists and belongs to the tenant
        stmt_client = select(AccountingClient).where(
            (AccountingClient.id == client_id) &
            (AccountingClient.tenant_id == tenant_id)
        )
        res_client = await db.execute(stmt_client)
        client = res_client.scalar_one_or_none()
        if not client:
            raise ValueError("Cliente não encontrado neste escritório.")
        
        inbox.client_id = client_id
        inbox.customer_name = client.name
    else:
        inbox.client_id = None
        # Fallback to phone number naming
        norm_phone = _normalize_phone(inbox.phone_number)
        inbox.customer_name = f"Contato +{norm_phone}"

    await db.commit()
    await db.refresh(inbox)
    return inbox


async def convert_message_to_task(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    message_id: uuid.UUID,
    title: str,
    due_date: date,
    priority: str = "medium",
) -> DeadlineItem:
    """Converts a specific WhatsApp message body into a client's DeadlineItem (task)."""
    # 1. Fetch message and inbox
    stmt = select(WhatsAppMessage).where(
        (WhatsAppMessage.id == message_id) &
        (WhatsAppMessage.tenant_id == tenant_id)
    )
    result = await db.execute(stmt)
    message = result.scalar_one_or_none()

    if not message:
        raise ValueError("Mensagem não encontrada.")

    # 2. Get inbox
    stmt_inbox = select(WhatsAppInbox).where(WhatsAppInbox.id == message.inbox_id)
    res_inbox = await db.execute(stmt_inbox)
    inbox = res_inbox.scalar_one_or_none()

    if not inbox or not inbox.client_id:
        raise ValueError("Conversa sem cliente vinculado: vincule antes de criar tarefas")

    # 3. Create DeadlineItem
    task = DeadlineItem(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        client_id=inbox.client_id,
        title=title,
        category="operational",
        due_date=due_date,
        status="pending",
        priority=priority,
        description=f"Criado a partir de mensagem do WhatsApp:\n\n{message.body or '[Sem conteúdo de texto]'}"
    )
    db.add(task)
    
    # Create audit log event
    audit_evt = AuditEvent(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        action="whatsapp.convert_task",
        entity_type="deadline_item",
        entity_id=task.id,
        after_data={"title": title, "due_date": str(due_date), "message_id": str(message_id)}
    )
    db.add(audit_evt)

    await db.commit()
    await db.refresh(task)
    return task


# ---------------------------------------------------------------------------
# Mídia recebida: download seguro → storage → parser
# ---------------------------------------------------------------------------
# Antes o documento apontava para a URL do provedor e o parser tentava ler
# /tmp/{id}_{nome}, que nunca era baixado (parse sempre falhava).

MEDIA_MAX_BYTES = 20 * 1024 * 1024
MEDIA_TIMEOUT_S = 15.0
MEDIA_MAX_REDIRECTS = 3
MEDIA_SKIP_NO_STORAGE = "storage não configurado: mídia do WhatsApp não foi baixada"
_MEDIA_TRANSPORT = None  # testes injetam httpx.MockTransport aqui

# Mesma ideia do core/file_validator: tipo decidido pelos bytes, não pelo header.
_BINARY_MEDIA = (
    ("application/pdf", ".pdf"),
    ("image/png", ".png"),
    ("image/jpeg", ".jpg"),
    ("image/gif", ".gif"),
    ("image/webp", ".webp"),
    ("application/zip", ".zip"),
)


class MediaRejected(Exception):
    """Mídia recusada (host, tamanho, tipo ou rede). Mensagem vai para parse_error."""


async def _resolve_host(host: str) -> list[str]:
    from app.core import safe_http

    return await safe_http.resolve_host(host)


async def _check_media_url(url: str) -> list[str]:
    """Anti-SSRF (core/safe_http): só https, porta 443, sem credencial, host
    público. Devolve os IPs validados; a conexão usa um deles (sem nova
    resolução de DNS, contra DNS rebinding)."""
    from app.core import safe_http

    try:
        _host, ips = await safe_http.resolve_public_ips(url, resolver=_resolve_host)
    except safe_http.UnsafeURL as exc:
        raise MediaRejected(f"mídia recusada: {exc}")
    return ips


async def download_media(url: str) -> tuple[bytes, str]:
    """Baixa a mídia com timeout, teto de tamanho e redirects revalidados.

    Cada salto: valida a URL, resolve o DNS uma vez e conecta no IP validado
    (Host e SNI com o nome original). Cliente novo por salto: a conexão de um
    host nunca é reaproveitada para outro que caia no mesmo IP.
    """
    import httpx

    from app.core import safe_http

    for _ in range(MEDIA_MAX_REDIRECTS + 1):
        ips = await _check_media_url(url)
        pinned_url, pin_headers, extensions = safe_http.pinned(url, ips[0])
        async with httpx.AsyncClient(
            timeout=MEDIA_TIMEOUT_S, follow_redirects=False, transport=_MEDIA_TRANSPORT
        ) as client:
            try:
                async with client.stream(
                    "GET", pinned_url, headers=pin_headers, extensions=extensions
                ) as resp:
                    if resp.is_redirect:
                        location = resp.headers.get("location")
                        if not location:
                            raise MediaRejected("mídia recusada: redirect sem destino")
                        # Junta com a URL lógica (nome), não com a do IP.
                        url = str(httpx.URL(url).join(location))
                        continue
                    if resp.status_code != 200:
                        raise MediaRejected(f"falha ao baixar mídia (HTTP {resp.status_code})")
                    declared = resp.headers.get("content-length")
                    if declared and declared.isdigit() and int(declared) > MEDIA_MAX_BYTES:
                        raise MediaRejected("mídia recusada: maior que 20 MB")
                    chunks: list[bytes] = []
                    size = 0
                    async for chunk in resp.aiter_bytes():
                        size += len(chunk)
                        if size > MEDIA_MAX_BYTES:
                            raise MediaRejected("mídia recusada: maior que 20 MB")
                        chunks.append(chunk)
                    return b"".join(chunks), resp.headers.get("content-type", "")
            except httpx.HTTPError as exc:
                raise MediaRejected(f"falha ao baixar mídia ({type(exc).__name__})")
    raise MediaRejected("mídia recusada: redirects demais")


def detect_media_type(data: bytes, name: str, declared: str = "") -> tuple[str, str] | None:
    """(mime, extensão) a partir dos bytes; None se não estiver na allowlist."""
    from pathlib import Path

    from app.core.file_validator import matches_mime

    for mime, ext in _BINARY_MEDIA:
        if matches_mime(data, mime):
            if ext == ".zip":
                name_ext = Path(name).suffix.lower()
                if name_ext in (".xlsx", ".docx"):
                    return mime, name_ext
            return mime, ext
    if not matches_mime(data, "text/plain"):
        return None
    head = data[:2048].lstrip(b"\xef\xbb\xbf \t\r\n")
    if b"<OFX>" in data[:65536].upper():
        return "application/x-ofx", ".ofx"
    if head.startswith(b"<"):
        return "application/xml", ".xml"
    if "csv" in declared.lower() or Path(name).suffix.lower() == ".csv":
        return "text/csv", ".csv"
    return "text/plain", ".txt"


async def ingest_whatsapp_media(
    document_id: uuid.UUID,
    media_url: Optional[str],
    tenant_id: uuid.UUID,
    meta_media_id: Optional[str] = None,
) -> None:
    """Background: baixa a mídia, sobe para documents/<tenant>/..., agenda o parser.

    Com `meta_media_id` (WhatsApp oficial) a mídia vem da Graph API com o
    token do escritório; sem ele, da URL do provedor (anti-SSRF)."""
    import tempfile
    from pathlib import Path

    from app.core import storage as _storage
    from app.core.deps import _set_current_tenant_context, get_sessionmaker
    from app.core.document_links import DOCUMENTS_BUCKET, storage_ref

    async def _finish(**fields: Any) -> Optional[ClientDocument]:
        async with get_sessionmaker()() as db:
            await _set_current_tenant_context(db, tenant_id)
            res = await db.execute(
                select(ClientDocument).where(
                    (ClientDocument.id == document_id) & (ClientDocument.tenant_id == tenant_id)
                )
            )
            doc = res.scalar_one_or_none()
            if doc is None:
                return None
            for key, value in fields.items():
                setattr(doc, key, value)
            await db.commit()
            await db.refresh(doc)
            return doc

    async with get_sessionmaker()() as db:
        await _set_current_tenant_context(db, tenant_id)
        res = await db.execute(
            select(ClientDocument.name).where(
                (ClientDocument.id == document_id) & (ClientDocument.tenant_id == tenant_id)
            )
        )
        name = res.scalar_one_or_none()
    if name is None:
        return

    try:
        if meta_media_id:
            data, declared = await _baixar_midia_meta(tenant_id, meta_media_id)
        else:
            data, declared = await download_media(media_url)
        detected = detect_media_type(data, name, declared)
        if detected is None:
            raise MediaRejected("mídia recusada: tipo de arquivo não permitido")
        mime, ext = detected
        path = f"{tenant_id}/{uuid.uuid4().hex}{ext}"
        await _storage.upload_bytes(DOCUMENTS_BUCKET, path, data, mime)
    except MediaRejected as exc:
        logger.warning("Mídia do WhatsApp recusada (doc %s): %s", document_id, exc)
        await _finish(parse_status="failed", parse_error=str(exc))
        return
    except Exception:  # noqa: BLE001 — storage fora: registra e não derruba o worker
        logger.exception("Falha ao salvar mídia do WhatsApp (doc %s)", document_id)
        await _finish(parse_status="failed", parse_error="falha ao salvar mídia no storage")
        return

    if Path(name).suffix.lower() != ext:
        name = f"{Path(name).stem}{ext}"
    await _finish(file_url=storage_ref(path), name=name, parse_status="processing", parse_error=None)

    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
        tmp.write(data)
        tmp_path = tmp.name
    from app.api.v1.endpoints.operations import _parse_document_background

    await _parse_document_background(document_id, tmp_path, name, tenant_id)


# ---------------------------------------------------------------------------
# WhatsApp oficial da Meta (Lote N3: WPP-01, WPP-02 e WPP-03)
# ---------------------------------------------------------------------------

WHATSAPP_META_MIDIA = "whatsapp.meta_midia"
WHATSAPP_ASSISTENTE = "whatsapp.assistente"


class ForaDaJanela(Exception):
    """Texto livre fora da janela de 24 h: a Meta só aceita modelo aprovado."""


class WhatsAppNaoConectado(Exception):
    """O escritório ainda não conectou o número oficial (Embedded Signup)."""


def contexto_token(tenant_id: uuid.UUID | str) -> str:
    """Dados associados da cifra do token: um token copiado para outro
    escritório não decifra."""
    return f"whatsapp-token:{tenant_id}"


async def conexao_do_escritorio(db: AsyncSession, tenant_id: uuid.UUID, *, so_ativa: bool = True):
    from app.models.whatsapp import CONEXAO_CONECTADA, WhatsAppConnection

    stmt = select(WhatsAppConnection).where(WhatsAppConnection.tenant_id == tenant_id)
    if so_ativa:
        stmt = stmt.where(WhatsAppConnection.status == CONEXAO_CONECTADA)
    return (await db.execute(stmt)).scalar_one_or_none()


def token_da_conexao(conexao) -> Optional[str]:
    from app.core import campo_cifrado

    return campo_cifrado.decifrar(conexao.access_token_cifrado, contexto=contexto_token(conexao.tenant_id))


def _destinatario(phone: str) -> str:
    """A Cloud API recebe o número só com dígitos, com DDI."""
    return _normalize_phone(phone)


async def _registrar_saida(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    inbox: WhatsAppInbox,
    *,
    body: Optional[str],
    message_type: str,
    media_url: Optional[str],
    status: str,
    external_id: Optional[str],
    erro: Optional[str],
    remetente: str = "Escritório",
) -> WhatsAppMessage:
    message = WhatsAppMessage(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        inbox_id=inbox.id,
        direction="outbound",
        sender_name=remetente,
        sender_phone=None,
        message_type=message_type,
        body=body,
        media_url=media_url,
        external_message_id=external_id,
        status=status,
        error_message=erro,
    )
    db.add(message)
    inbox.last_message_at = func.now()
    inbox.last_message_preview = body if body else "Arquivo enviado"
    await db.commit()
    await db.refresh(message)
    return message


async def _enviar_pela_meta(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    inbox: WhatsAppInbox,
    *,
    body: str,
    media_url: Optional[str],
    message_type: str,
    remetente: str = "Escritório",
) -> WhatsAppMessage:
    from app.services import whatsapp_meta

    conexao = await conexao_do_escritorio(db, tenant_id)
    if conexao is None:
        raise WhatsAppNaoConectado()
    if not whatsapp_meta.janela_aberta(inbox.last_inbound_at):
        raise ForaDaJanela()
    texto = body or ""
    if media_url:
        # A Cloud API manda arquivo por id ou link; o link do anexo segue no texto.
        texto = f"{texto}\n{media_url}".strip()
    try:
        token = token_da_conexao(conexao)
        external_id = await whatsapp_meta.enviar_texto(
            conexao.phone_number_id, token or "", _destinatario(inbox.phone_number), texto
        )
    except whatsapp_meta.MetaErro as exc:
        logger.info("whatsapp_meta_envio_falhou conversa=%s codigo=%s", inbox.id, exc.codigo)
        return await _registrar_saida(
            db, tenant_id, inbox, body=body, message_type=message_type, media_url=media_url,
            status="failed", external_id=None, erro=exc.mensagem, remetente=remetente,
        )
    return await _registrar_saida(
        db, tenant_id, inbox, body=body, message_type=message_type, media_url=media_url,
        status="sent", external_id=external_id, erro=None, remetente=remetente,
    )


async def send_template_message(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    inbox: WhatsAppInbox,
    nome: str,
    idioma: str = "pt_BR",
    parametros: Optional[List[str]] = None,
) -> WhatsAppMessage:
    """Envia um modelo aprovado pela Meta (vale fora da janela de 24 h)."""
    from app.services import whatsapp_meta

    conexao = await conexao_do_escritorio(db, tenant_id)
    if conexao is None or not whatsapp_meta.provider_ativo():
        raise WhatsAppNaoConectado()
    resumo = f"[Modelo {nome}]" + (f" {' | '.join(parametros)}" if parametros else "")
    try:
        external_id = await whatsapp_meta.enviar_modelo(
            conexao.phone_number_id, token_da_conexao(conexao) or "",
            _destinatario(inbox.phone_number), nome, idioma, parametros,
        )
    except whatsapp_meta.MetaErro as exc:
        logger.info("whatsapp_meta_modelo_falhou conversa=%s codigo=%s", inbox.id, exc.codigo)
        return await _registrar_saida(
            db, tenant_id, inbox, body=resumo, message_type="template", media_url=None,
            status="failed", external_id=None, erro=exc.mensagem,
        )
    return await _registrar_saida(
        db, tenant_id, inbox, body=resumo, message_type="template", media_url=None,
        status="sent", external_id=external_id, erro=None,
    )


async def _baixar_midia_meta(tenant_id: uuid.UUID, media_id: str) -> tuple[bytes, str]:
    from app.core.deps import _set_current_tenant_context, get_sessionmaker
    from app.services import whatsapp_meta

    async with get_sessionmaker()() as db:
        await _set_current_tenant_context(db, tenant_id)
        conexao = await conexao_do_escritorio(db, tenant_id)
        token = token_da_conexao(conexao) if conexao else None
    if not token:
        raise MediaRejected("mídia recusada: WhatsApp do escritório desconectado")
    try:
        return await whatsapp_meta.baixar_midia(media_id, token)
    except whatsapp_meta.MetaErro as exc:
        raise MediaRejected(f"mídia recusada: {exc.mensagem}")


_STATUS_ORDEM = {"simulated": 0, "failed": 0, "sent": 1, "delivered": 2, "read": 3}


async def process_meta_webhook(db: AsyncSession, payload: Dict[str, Any]) -> Dict[str, int]:
    """Grava mensagens e status vindos do webhook oficial (assinatura já conferida).

    O escritório é achado pelo phone_number_id do número conectado. Mensagem
    repetida (a Meta reenvia quando não recebe 200 a tempo) é ignorada pelo id.
    Mídia e resposta do assistente vão para a fila de jobs: o webhook responde
    rápido e nada depende de BackgroundTasks (que não roda no Cloud Run).
    """
    from app.core.deps import _set_current_tenant_context
    from app.models.whatsapp import CONEXAO_CONECTADA, WhatsAppConnection
    from app.services import job_queue, whatsapp_meta

    eventos = whatsapp_meta.ler_eventos(payload)
    contagem = {"mensagens": 0, "status": 0, "ignoradas": 0}
    conexoes: dict[str, Any] = {}
    enfileirou = False

    async def _conexao(pnid: str):
        if pnid not in conexoes:
            res = await db.execute(
                select(WhatsAppConnection).where(
                    (WhatsAppConnection.phone_number_id == pnid)
                    & (WhatsAppConnection.status == CONEXAO_CONECTADA)
                )
            )
            conexoes[pnid] = res.scalar_one_or_none()
        return conexoes[pnid]

    for m in eventos.mensagens:
        conexao = await _conexao(m.phone_number_id)
        if conexao is None:
            contagem["ignoradas"] += 1
            continue
        tenant_id = conexao.tenant_id
        await _set_current_tenant_context(db, tenant_id)
        repetida = await db.execute(
            select(WhatsAppMessage.id).where(
                (WhatsAppMessage.tenant_id == tenant_id)
                & (WhatsAppMessage.external_message_id == m.id_externo)
            )
        )
        if repetida.first() is not None:
            contagem["ignoradas"] += 1
            continue

        telefone = f"+{m.de}"
        res = await db.execute(
            select(WhatsAppInbox).where(
                (WhatsAppInbox.tenant_id == tenant_id) & (WhatsAppInbox.phone_number == telefone)
            )
        )
        inbox = res.scalar_one_or_none()
        if inbox is None:
            client = await _find_client_by_phone(db, tenant_id, telefone)
            inbox = WhatsAppInbox(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                client_id=client.id if client else None,
                phone_number=telefone,
                customer_name=(client.name if client else None) or m.nome or f"Contato +{m.de}",
                unread_count=0,
                status="active",
            )
            db.add(inbox)
            await db.flush()
        elif not inbox.client_id:
            client = await _find_client_by_phone(db, tenant_id, telefone)
            if client:
                inbox.client_id = client.id
                inbox.customer_name = client.name

        corpo = m.texto or (m.nome_arquivo if m.media_id else None)
        message = WhatsAppMessage(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            inbox_id=inbox.id,
            direction="inbound",
            sender_name=m.nome,
            sender_phone=telefone,
            message_type=m.tipo,
            body=corpo,
            media_url=None,
            external_message_id=m.id_externo,
            status="delivered",
        )
        db.add(message)
        agora = datetime.now(timezone.utc)
        inbox.last_message_at = agora
        inbox.last_inbound_at = agora
        inbox.last_message_preview = corpo or "Arquivo recebido"
        inbox.unread_count = (inbox.unread_count or 0) + 1

        if (
            m.media_id
            and m.tipo in ("document", "image")
            and inbox.client_id
            and await _document_limit_ok(db, tenant_id, inbox.client_id)
        ):
            from app.core import storage as _storage

            nome_doc = m.nome_arquivo or m.texto or f"Doc WhatsApp - {agora.strftime('%Y%m%d_%H%M%S')}"
            pode = _storage._storage_configured()
            document = ClientDocument(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                client_id=inbox.client_id,
                name=nome_doc[:255],
                document_type="other",
                status="available",
                file_url=f"whatsapp-meta:{m.media_id}",
                parse_status="processing" if pode else "skipped",
                parse_error=None if pode else MEDIA_SKIP_NO_STORAGE,
            )
            db.add(document)
            await db.flush()
            if pode:
                await job_queue.enqueue(
                    db,
                    WHATSAPP_META_MIDIA,
                    {"document_id": str(document.id), "media_id": m.media_id},
                    tenant_id,
                    idempotency_key=f"{WHATSAPP_META_MIDIA}:{m.id_externo}",
                )
                enfileirou = True

        if m.tipo == "text" and m.texto:
            from app.services import whatsapp_assistente

            if whatsapp_assistente.ativo():
                await job_queue.enqueue(
                    db,
                    WHATSAPP_ASSISTENTE,
                    {"inbox_id": str(inbox.id), "message_id": str(message.id)},
                    tenant_id,
                    idempotency_key=f"{WHATSAPP_ASSISTENTE}:{m.id_externo}",
                    max_attempts=1,
                )
                enfileirou = True

        await db.commit()
        contagem["mensagens"] += 1

    for st in eventos.status:
        conexao = await _conexao(st.phone_number_id)
        if conexao is None:
            continue
        await _set_current_tenant_context(db, conexao.tenant_id)
        res = await db.execute(
            select(WhatsAppMessage).where(
                (WhatsAppMessage.tenant_id == conexao.tenant_id)
                & (WhatsAppMessage.external_message_id == st.id_externo)
            )
        )
        msg = res.scalar_one_or_none()
        if msg is None:
            continue
        if st.status == "failed":
            msg.status = "failed"
            msg.error_message = st.erro
        elif _STATUS_ORDEM.get(st.status, -1) > _STATUS_ORDEM.get(msg.status, -1):
            # Status chegam fora de ordem: "read" nunca volta para "delivered".
            msg.status = st.status
        await db.commit()
        contagem["status"] += 1

    if enfileirou:
        job_queue.kick()
    return contagem


async def responder_pelo_assistente(db: AsyncSession, tenant_id: uuid.UUID, inbox_id: uuid.UUID, message_id: uuid.UUID) -> Optional[WhatsAppMessage]:
    """Job: resposta automática do assistente (WPP-03), só dentro do escopo do
    atendimento contábil e só dentro da janela de 24 h."""
    from app.services import whatsapp_assistente, whatsapp_meta

    if not (whatsapp_assistente.ativo() and whatsapp_meta.provider_ativo()):
        return None
    inbox = (await db.execute(
        select(WhatsAppInbox).where((WhatsAppInbox.id == inbox_id) & (WhatsAppInbox.tenant_id == tenant_id))
    )).scalar_one_or_none()
    pergunta = (await db.execute(
        select(WhatsAppMessage).where((WhatsAppMessage.id == message_id) & (WhatsAppMessage.tenant_id == tenant_id))
    )).scalar_one_or_none()
    if inbox is None or pergunta is None or not pergunta.body:
        return None
    resposta = await whatsapp_assistente.responder(pergunta.body, cliente_vinculado=bool(inbox.client_id))
    if not resposta:
        return None
    try:
        return await _enviar_pela_meta(
            db, tenant_id, inbox, body=resposta, media_url=None, message_type="text",
            remetente="Assistente do escritório",
        )
    except (ForaDaJanela, WhatsAppNaoConectado):
        return None
