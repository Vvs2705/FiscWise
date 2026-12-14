"""Convites da equipe do escritório (módulo Equipe, EQP-01).

O dono ou um administrador convida alguém por e-mail com o papel de
administrador ou contador. O convite guarda só o hash SHA-256 do token do
link (nunca o token puro), vale 7 dias e é de uso único. Ao aceitar, a pessoa
escolhe a senha e vira usuária do escritório (tabela users).
"""

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, UUID as SQLUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantBase

# Estados do convite.
CONVITE_PENDENTE = "pending"
CONVITE_ACEITO = "accepted"
CONVITE_CANCELADO = "revoked"


class TeamInvite(Base, TenantBase):
    __tablename__ = "team_invites"
    __table_args__ = (UniqueConstraint("token_hash", name="uq_team_invites_token_hash"),)

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        SQLUUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    full_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    # Papel que a pessoa recebe ao aceitar: "admin" ou "member" (contador).
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    token_hash: Mapped[str] = mapped_column(
        String(128), nullable=False, comment="SHA-256 do token do link. O token puro nunca é gravado."
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=CONVITE_PENDENTE, server_default=CONVITE_PENDENTE, index=True
    )
    invited_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        SQLUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    accepted_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        SQLUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    def __repr__(self) -> str:
        return f"<TeamInvite(id={self.id}, tenant_id={self.tenant_id}, status={self.status})>"
