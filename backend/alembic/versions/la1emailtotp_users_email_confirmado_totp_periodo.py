"""users.email_verified_at e users.totp_last_period (Lote A: SEC-M5 e SEC-B2).

- email_verified_at: quando o e-mail da conta foi confirmado (link de
  confirmação, Google com e-mail verificado, link do portal ou redefinição de
  senha). Login Google numa conta com e-mail NÃO confirmado invalida a senha
  antiga (quem criou a conta com o e-mail de outra pessoa perde o acesso).
  Contas que já existem ficam como confirmadas (preenchido com created_at):
  ninguém é bloqueado nem perde a senha por causa desta migração.
- totp_last_period: último período TOTP (30 s) aceito no login; o mesmo código
  não entra duas vezes. Nulo = nenhum ainda.

Só acrescenta colunas; a única escrita é preencher email_verified_at das
contas existentes. Volta: o downgrade remove as duas colunas.

Revision ID: la1emailtotp
Revises: z2c3senhaexpirada
Create Date: 2026-12-14
"""

from alembic import op
import sqlalchemy as sa

revision = "la1emailtotp"
down_revision = "z2c3senhaexpirada"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("totp_last_period", sa.BigInteger(), nullable=True))
    op.execute(
        "UPDATE users SET email_verified_at = COALESCE(created_at, CURRENT_TIMESTAMP) "
        "WHERE email_verified_at IS NULL"
    )


def downgrade() -> None:
    op.drop_column("users", "totp_last_period")
    op.drop_column("users", "email_verified_at")
