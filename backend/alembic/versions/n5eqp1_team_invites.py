"""Convites da equipe do escritório (Lote N5, EQP-01).

Cria a tabela team_invites com RLS forçada e a policy tenant_isolation, no
mesmo padrão das outras tabelas com tenant_id. Só acrescenta: nenhuma tabela
ou coluna existente muda e nenhum dado é apagado. Volta: o downgrade remove a
tabela nova (que só guarda convites).

Revision ID: n5eqp1
Revises: la1emailtotp
Create Date: 2026-12-14
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "n5eqp1"
down_revision = "la1emailtotp"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "team_invites",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("full_name", sa.String(255), nullable=True),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("token_hash", sa.String(128), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("invited_by", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("accepted_user_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("token_hash", name="uq_team_invites_token_hash"),
        sa.CheckConstraint("role IN ('admin','member')", name="ck_team_invites_role"),
        sa.CheckConstraint("status IN ('pending','accepted','revoked')", name="ck_team_invites_status"),
    )
    op.create_index("ix_team_invites_tenant_id", "team_invites", ["tenant_id"])
    op.create_index("ix_team_invites_email", "team_invites", ["email"])
    op.create_index("ix_team_invites_status", "team_invites", ["status"])

    op.execute("ALTER TABLE team_invites ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE team_invites FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON team_invites
            USING ((tenant_id = current_app_tenant_id()) OR (current_app_tenant_id() IS NULL))
            WITH CHECK ((tenant_id = current_app_tenant_id()) OR (current_app_tenant_id() IS NULL))
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON team_invites")
    op.drop_index("ix_team_invites_status", table_name="team_invites")
    op.drop_index("ix_team_invites_email", table_name="team_invites")
    op.drop_index("ix_team_invites_tenant_id", table_name="team_invites")
    op.drop_table("team_invites")
