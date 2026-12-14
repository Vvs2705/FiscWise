"""Credenciais do SERPRO Integra Contador por escritório (Lote N2, ECAC-02).

Cria a tabela serpro_credenciais (Consumer Key e Secret cifrados como o cofre
A1, mais o e-CNPJ do cofre usado no TLS mútuo) com RLS forçada e a policy
tenant_isolation, no mesmo padrão das outras tabelas com tenant_id. Só
acrescenta: nenhuma tabela ou coluna existente muda e nenhum dado é apagado.
Volta: o downgrade remove só a tabela nova.

Revision ID: n2serpro1
Revises: n5eqp1
Create Date: 2026-12-14
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "n2serpro1"
down_revision = "n5eqp1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "serpro_credenciais",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("consumer_key_cifrada", sa.LargeBinary(), nullable=False),
        sa.Column("consumer_secret_cifrado", sa.LargeBinary(), nullable=False),
        sa.Column("consumer_key_final", sa.String(4), nullable=False),
        sa.Column("chave_versao", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("certificado_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("certificados_a1.id", ondelete="SET NULL"), nullable=True),
        sa.Column("contratante_cnpj", sa.String(14), nullable=False),
        sa.Column("autor_pedido_cnpj", sa.String(14), nullable=False),
        sa.Column("ultimo_teste_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ultimo_teste_ok", sa.Boolean(), nullable=True),
        sa.Column("atualizado_por_user_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", name="uq_serpro_credenciais_tenant"),
    )
    op.create_index("ix_serpro_credenciais_tenant_id", "serpro_credenciais", ["tenant_id"])

    op.execute("ALTER TABLE serpro_credenciais ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE serpro_credenciais FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON serpro_credenciais
            USING ((tenant_id = current_app_tenant_id()) OR (current_app_tenant_id() IS NULL))
            WITH CHECK ((tenant_id = current_app_tenant_id()) OR (current_app_tenant_id() IS NULL))
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON serpro_credenciais")
    op.drop_index("ix_serpro_credenciais_tenant_id", table_name="serpro_credenciais")
    op.drop_table("serpro_credenciais")
