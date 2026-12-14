import uuid
from datetime import date, datetime
from typing import Optional, Any, List, Dict

import sqlalchemy as sa
from sqlalchemy import Date, DateTime, ForeignKey, String, Text, UUID as SQLUUID
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TenantBase

class EcacProxy(Base, TenantBase):
    """e-CAC Proxy records."""
    __tablename__ = "ecac_proxies"

    client_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        SQLUUID(as_uuid=True),
        ForeignKey("accounting_clients.id", ondelete="CASCADE"),
        nullable=True,
    )
    outorgante_cpf_cnpj: Mapped[str] = mapped_column(String(14), nullable=False)
    outorgante_nome: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    procurador_cpf: Mapped[str] = mapped_column(String(11), nullable=False)
    tipo: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)  # 'e-CAC', 'NFS-e', etc.
    servicos_autorizados: Mapped[Optional[List[Any]]] = mapped_column(JSONB, nullable=True, default=[])
    data_inicio: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    data_validade: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[Optional[str]] = mapped_column(String(20), default="ativa", server_default="ativa")
    ultima_verificacao: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    client = relationship("AccountingClient", lazy="joined")


class EcacFiscalSituation(Base, TenantBase):
    """e-CAC Fiscal Situation records."""
    __tablename__ = "ecac_fiscal_situations"

    client_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        SQLUUID(as_uuid=True),
        ForeignKey("accounting_clients.id", ondelete="CASCADE"),
        nullable=True,
    )
    cpf_cnpj: Mapped[str] = mapped_column(String(14), nullable=False)
    status_geral: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    pendencias: Mapped[Optional[List[Any]]] = mapped_column(JSONB, nullable=True, default=[])
    debitos: Mapped[Optional[List[Any]]] = mapped_column(JSONB, nullable=True, default=[])
    certidao_status: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    certidao_validade: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    raw_response: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    consultado_em: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), server_default=sa.func.now(), nullable=True)

    # Relationships
    client = relationship("AccountingClient", lazy="joined")


class SerproCredencial(Base, TenantBase):
    """Credenciais do SERPRO Integra Contador de um escritório (ECAC-02).

    Consumer Key e Consumer Secret ficam cifrados com a chave do cofre A1
    (AES-256-GCM, app/domain/certificados/cofre.py; dados associados com o
    escritório, o id desta linha e o campo). O certificado do TLS mútuo é o
    e-CNPJ do escritório que já está no cofre (certificado_id). Em claro ficam
    só os CNPJs do contrato e os 4 últimos caracteres da chave, para a tela.
    Nada disto sai em API, log ou exportação (o regex LGPD exclui "cifr").
    """

    __tablename__ = "serpro_credenciais"
    __table_args__ = (sa.UniqueConstraint("tenant_id", name="uq_serpro_credenciais_tenant"),)

    consumer_key_cifrada: Mapped[bytes] = mapped_column(sa.LargeBinary, nullable=False)
    consumer_secret_cifrado: Mapped[bytes] = mapped_column(sa.LargeBinary, nullable=False)
    consumer_key_final: Mapped[str] = mapped_column(String(4), nullable=False)
    chave_versao: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=1, server_default="1")
    certificado_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        SQLUUID(as_uuid=True), ForeignKey("certificados_a1.id", ondelete="SET NULL"), nullable=True
    )
    contratante_cnpj: Mapped[str] = mapped_column(String(14), nullable=False)
    autor_pedido_cnpj: Mapped[str] = mapped_column(String(14), nullable=False)
    ultimo_teste_em: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ultimo_teste_ok: Mapped[Optional[bool]] = mapped_column(sa.Boolean, nullable=True)
    atualizado_por_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        SQLUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
