"""Troca de plano agendada para o fim do período pago (downgrade).

Acrescenta três colunas anuláveis em tenant_subscriptions: o plano, o ciclo e a
data em que a troca passa a valer. Só acrescenta: nenhuma coluna existente muda
e nenhum dado é apagado. Volta: o downgrade remove as três colunas.

Revision ID: t1troca1
Revises: n2serpro1
Create Date: 2026-12-14
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "t1troca1"
down_revision = "n2serpro1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tenant_subscriptions",
        sa.Column(
            "pending_plan_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("plans.id", ondelete="SET NULL", name="fk_tenant_subscriptions_pending_plan"),
            nullable=True,
        ),
    )
    op.add_column("tenant_subscriptions", sa.Column("pending_billing_cycle", sa.String(20), nullable=True))
    op.add_column(
        "tenant_subscriptions",
        sa.Column("pending_change_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_tenant_subscriptions_pending_change_at", "tenant_subscriptions", ["pending_change_at"],
        postgresql_where=sa.text("pending_plan_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_tenant_subscriptions_pending_change_at", table_name="tenant_subscriptions")
    op.drop_constraint("fk_tenant_subscriptions_pending_plan", "tenant_subscriptions", type_="foreignkey")
    op.drop_column("tenant_subscriptions", "pending_change_at")
    op.drop_column("tenant_subscriptions", "pending_billing_cycle")
    op.drop_column("tenant_subscriptions", "pending_plan_id")
