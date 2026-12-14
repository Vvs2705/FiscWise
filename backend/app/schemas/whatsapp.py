"""
Pydantic schemas for the WhatsApp integration.
"""

import uuid
from datetime import date, datetime
from typing import Optional
from pydantic import BaseModel, Field, field_validator


def _so_https(v: Optional[str]) -> Optional[str]:
    """media_url só https (SEC-B17): nada de javascript:, data: ou http:."""
    if v is None:
        return None
    v = v.strip()
    if not v:
        return None
    if not v.lower().startswith("https://"):
        raise ValueError("media_url precisa começar com https://")
    return v


class WhatsAppMessageOut(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    inbox_id: uuid.UUID
    direction: str
    sender_name: Optional[str] = None
    sender_phone: Optional[str] = None
    message_type: str
    body: Optional[str] = None
    media_url: Optional[str] = None
    external_message_id: Optional[str] = None
    error_message: Optional[str] = None
    status: str
    created_at: datetime

    class Config:
        from_attributes = True


class WhatsAppInboxOut(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    client_id: Optional[uuid.UUID] = None
    phone_number: str
    customer_name: Optional[str] = None
    last_message_at: Optional[datetime] = None
    last_message_preview: Optional[str] = None
    unread_count: int
    status: str
    created_at: datetime
    updated_at: datetime
    # Sem o WhatsApp oficial ligado e conectado, envios não chegam ao cliente.
    simulated: bool = True
    # Janela de atendimento de 24 h da Meta: texto livre só com ela aberta.
    janela_aberta: bool = False
    last_inbound_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class SendWhatsAppRequest(BaseModel):
    body: str = Field(..., description="Corpo do texto da mensagem")
    media_url: Optional[str] = Field(None, description="URL opcional de arquivo anexo")
    message_type: str = Field("text", description="text | document | image")

    @field_validator("media_url")
    @classmethod
    def _media_https(cls, v: Optional[str]) -> Optional[str]:
        return _so_https(v)


class LinkInboxRequest(BaseModel):
    client_id: Optional[uuid.UUID] = Field(None, description="ID do Cliente a vincular (NULL para desvincular)")


class ConvertTaskRequest(BaseModel):
    title: str = Field(..., max_length=255, description="Título da tarefa")
    due_date: date = Field(..., description="Prazo de entrega da tarefa")
    priority: str = Field("medium", description="Priority level: low | medium | high")


class WhatsAppWebhookPayload(BaseModel):
    """
    Simula uma carga útil (payload) recebida de Evolution API ou Zapi.
    """
    sender_phone: str = Field(..., description="Telefone do remetente (ex: +5511999999999)")
    sender_name: Optional[str] = Field(None, description="Nome do remetente")
    body: str = Field(..., description="Mensagem de texto ou descrição de anexo")
    message_type: str = Field("text", description="text | document | image | audio")
    media_url: Optional[str] = Field(None, description="URL do arquivo de mídia associado")
    external_message_id: Optional[str] = Field(None, description="ID único do gateway")

    @field_validator("media_url")
    @classmethod
    def _media_https(cls, v: Optional[str]) -> Optional[str]:
        return _so_https(v)


# ── WhatsApp oficial da Meta (Lote N3) ───────────────────────────────────────

class SendTemplateRequest(BaseModel):
    """Modelo aprovado pela Meta: é o único envio aceito fora da janela de 24 h."""
    nome: str = Field(..., pattern=r"^[a-z0-9_]{1,512}$", description="Nome do modelo aprovado")
    idioma: str = Field("pt_BR", pattern=r"^[a-z]{2,3}(_[A-Z]{2})?$")
    parametros: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("parametros")
    @classmethod
    def _parametros_curtos(cls, v: list[str]) -> list[str]:
        limpos = [p.strip() for p in v]
        if any(not p or len(p) > 1024 for p in limpos):
            raise ValueError("Cada parâmetro precisa ter de 1 a 1024 caracteres.")
        return limpos


class ConectarWhatsAppRequest(BaseModel):
    """Dados que o Embedded Signup devolve ao navegador (evento FINISH + código)."""
    code: str = Field(..., min_length=10, max_length=2048)
    waba_id: str = Field(..., pattern=r"^\d{5,30}$")
    phone_number_id: str = Field(..., pattern=r"^\d{5,30}$")
    business_id: Optional[str] = Field(None, pattern=r"^\d{5,30}$")
    pin: Optional[str] = Field(
        None, pattern=r"^\d{6}$",
        description="PIN de 6 dígitos da verificação em duas etapas do número (opcional)",
    )


class ConexaoWhatsAppOut(BaseModel):
    provider: str
    habilitado: bool
    app_id: Optional[str] = None
    config_id: Optional[str] = None
    graph_api_version: str
    conectado: bool = False
    status: Optional[str] = None
    display_phone_number: Optional[str] = None
    verified_name: Optional[str] = None
    connected_at: Optional[datetime] = None
    # Só na resposta da conexão, quando o PIN foi gerado pelo sistema.
    pin_gerado: Optional[str] = None
