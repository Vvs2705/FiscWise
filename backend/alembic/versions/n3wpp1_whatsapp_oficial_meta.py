"""WhatsApp oficial da Meta (Lote N3, WPP-01 e WPP-02).

Só acrescenta:
- tabela whatsapp_connections (número de cada escritório conectado pelo
  Embedded Signup; token cifrado), com RLS forçada e a policy
  tenant_isolation, no mesmo padrão das outras tabelas com tenant_id;
- coluna whatsapp_inboxes.last_inbound_at (última mensagem do cliente, que
  abre a janela de 24 h da Meta), anulável.

Nenhuma tabela ou coluna existente muda de tipo e nenhum dado é apagado. Volta:
o downgrade remove a tabela e a coluna novas.

Revision ID: n3wpp1
Revises: n5eqp1
Create Date: 2026-12-14
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "n3wpp1"
down_revision = "n5eqp1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "whatsapp_connections",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("waba_id", sa.String(64), nullable=False),
        sa.Column("phone_number_id", sa.String(64), nullable=False),
        sa.Column("business_id", sa.String(64), nullable=True),
        sa.Column("display_phone_number", sa.String(40), nullable=True),
        sa.Column("verified_name", sa.String(255), nullable=True),
        sa.Column("access_token_cifrado", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="connected"),
        sa.Column("connected_by", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("connected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", name="uq_whatsapp_connections_tenant"),
        sa.UniqueConstraint("phone_number_id", name="uq_whatsapp_connections_phone_number_id"),
        sa.CheckConstraint(
            "status IN ('connected','disconnected','error')", name="ck_whatsapp_connections_status"
        ),
    )
    op.create_index("ix_whatsapp_connections_tenant_id", "whatsapp_connections", ["tenant_id"])

    op.execute("ALTER TABLE whatsapp_connections ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE whatsapp_connections FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON whatsapp_connections
            USING ((tenant_id = current_app_tenant_id()) OR (current_app_tenant_id() IS NULL))
            WITH CHECK ((tenant_id = current_app_tenant_id()) OR (current_app_tenant_id() IS NULL))
        """
    )

    op.add_column(
        "whatsapp_inboxes",
        sa.Column("last_inbound_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("whatsapp_inboxes", "last_inbound_at")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON whatsapp_connections")
    op.drop_index("ix_whatsapp_connections_tenant_id", table_name="whatsapp_connections")
    op.drop_table("whatsapp_connections")
