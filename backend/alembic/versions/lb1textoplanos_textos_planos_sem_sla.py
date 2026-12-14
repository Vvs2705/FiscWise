"""PLA-02 / PLA-03: textos dos planos sem promessas sem lastro.

Decisões D-01, D-02 e D-03 (padrão seguro): o Enterprise deixa de prometer
"SLA dedicado" e "migração assistida", e o Premium deixa de prometer usuários
sem limite enquanto o módulo de equipe não existir. Só texto e a marca de
exibição `migration_assisted`; preço, limites e permissões não mudam.

Migração de DADOS: só mescla com o sim do dono (regra 7 do plano de correções).
Ao mesclar, confira `alembic heads`: o down_revision tem de ser o head da main
naquele momento (hoje, o último da cadeia aberta pelas outras threads).

Revision ID: lb1textoplanos
Revises: la2emailunico
Create Date: 2026-12-14
"""
import sqlalchemy as sa
from alembic import op

revision = "lb1textoplanos"
down_revision = "la2emailunico"
branch_labels = None
depends_on = None

_NOVOS = {
    "enterprise": "Para redes e grandes escritórios, com contrato personalizado.",
    "premium": "Sem limite de clientes, com dossiê em PDF e IA fiscal sem limite mensal.",
}

# Textos gravados pela p2j8cd50hl7 (para o downgrade).
_ANTIGOS = {
    "enterprise": "Para redes e grandes escritórios: migração assistida, SLA dedicado e contrato personalizado.",
    "premium": "Sem limite de clientes e usuários, com dossiê em PDF e IA fiscal sem limite mensal.",
}


def _gravar(textos: dict) -> None:
    for slug, desc in textos.items():
        op.get_bind().execute(
            sa.text("UPDATE plans SET description = :d WHERE slug = :s"),
            {"d": desc, "s": slug},
        )


def upgrade() -> None:
    _gravar(_NOVOS)
    op.execute(
        "UPDATE plans SET features = features::jsonb - 'migration_assisted' "
        "WHERE slug = 'enterprise' AND features IS NOT NULL"
    )


def downgrade() -> None:
    _gravar(_ANTIGOS)
    op.execute(
        "UPDATE plans SET features = COALESCE(features::jsonb, '{}'::jsonb) "
        "|| '{\"migration_assisted\": true}'::jsonb WHERE slug = 'enterprise'"
    )
