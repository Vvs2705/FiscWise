"""Documento enviado pelo portal fica ligado ao pedido do checklist.

Acrescenta client_documents.checklist_item_id (anulável, FK com SET NULL e
índice). Conferir ou pedir reenvio do documento passa a atualizar o pedido do
checklist, e o portal mostra um item só em vez de dois. Só acrescenta: nada
existente muda e nenhum dado é apagado. Volta: o downgrade remove a coluna.

Revision ID: p1portal1
Revises: e1essencial1
Create Date: 2026-12-15
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "p1portal1"
down_revision = "e1essencial1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "client_documents",
        sa.Column(
            "checklist_item_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "document_checklist_items.id", ondelete="SET NULL",
                name="fk_client_documents_checklist_item",
            ),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_client_documents_checklist_item_id", "client_documents", ["checklist_item_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_client_documents_checklist_item_id", table_name="client_documents")
    op.drop_constraint("fk_client_documents_checklist_item", "client_documents", type_="foreignkey")
    op.drop_column("client_documents", "checklist_item_id")
