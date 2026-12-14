"""SEC-A3: e-mail de acesso único no sistema inteiro (índice em lower(email)).

PR SEPARADO, espera o "sim" do dono: o índice vale para todas as contas. O
código (Lote A) já recusa e-mail repetido entre escritórios no cadastro, no
convite e no link do portal; este índice fecha a corrida entre duas
requisições simultâneas e garante a regra no banco.

Antes de criar o índice, confere se já existem e-mails repetidos (sem
diferenciar maiúsculas). Se houver, PARA com erro e lista quantos são, sem
alterar nenhuma linha: o dono decide caso a caso (desativar, trocar o e-mail
de um acesso de portal etc.) e roda de novo. Consulta para ver os repetidos:

    SELECT lower(email), count(*) FROM users GROUP BY lower(email) HAVING count(*) > 1;

Também grava os e-mails em minúsculas (só onde muda alguma letra e não cria
repetido, garantido pela checagem acima). O índice antigo uq_users_tenant_email
(tenant_id, email) continua: não atrapalha e a volta fica simples.

Volta: o downgrade remove o índice (os e-mails continuam em minúsculas).

Revision ID: la2emailunico
Revises: a3d4politicamodelos
Create Date: 2026-12-14
"""

from alembic import op
import sqlalchemy as sa

revision = "la2emailunico"
down_revision = "a3d4politicamodelos"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    repetidos = bind.execute(
        sa.text(
            "SELECT count(*) FROM (SELECT lower(email) FROM users "
            "GROUP BY lower(email) HAVING count(*) > 1) AS r"
        )
    ).scalar()
    if repetidos:
        raise RuntimeError(
            f"{repetidos} e-mail(s) aparecem em mais de uma conta (sem diferenciar maiúsculas). "
            "Resolva antes de criar o índice único; nenhuma linha foi alterada. "
            "Veja a consulta no cabeçalho desta migração."
        )
    op.execute("UPDATE users SET email = lower(email) WHERE email <> lower(email)")
    op.create_index(
        "uq_users_email_lower",
        "users",
        [sa.text("lower(email)")],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_users_email_lower", table_name="users")
