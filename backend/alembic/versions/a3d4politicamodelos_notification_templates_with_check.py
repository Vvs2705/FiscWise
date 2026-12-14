"""SEC-B14: escritório não grava modelo de notificação global.

A policy `tenant_isolation` de notification_templates (origem 20260525j,
ajustada em u7w8forcerls) usava a MESMA expressão no USING e no WITH CHECK:
`tenant_id = current_app_tenant_id() OR tenant_id IS NULL`. O "OR tenant_id IS
NULL" serve para LER os modelos globais do sistema, mas no WITH CHECK deixava
uma requisição de qualquer escritório gravar (ou transformar em) um modelo com
tenant_id NULL, que passaria a valer para todos os escritórios.

O que muda (só a policy; nenhuma linha é alterada):
- USING continua igual: o escritório lê os próprios modelos e os globais;
  rotina do sistema (sem contexto) lê tudo.
- WITH CHECK fica `tenant_id = current_app_tenant_id() OR
  current_app_tenant_id() IS NULL`: com escritório no contexto só grava modelo
  dele; modelo global só é criado por rotina do sistema/migração (sem
  contexto). Hoje nenhum código da API grava modelo de notificação.

Volta: o downgrade recria a policy exatamente como u7w8forcerls deixou.

Revision ID: a3d4politicamodelos
Revises: la1emailtotp
Create Date: 2026-12-14
"""

from alembic import op

revision = "a3d4politicamodelos"
down_revision = "la1emailtotp"
branch_labels = None
depends_on = None

TABELA = "notification_templates"
POLICY = "tenant_isolation"

_USING = (
    "(tenant_id = current_app_tenant_id() OR tenant_id IS NULL) "
    "OR (current_app_tenant_id() IS NULL)"
)
_CHECK_NOVO = "tenant_id = current_app_tenant_id() OR current_app_tenant_id() IS NULL"
# Como u7w8forcerls deixou (USING e WITH CHECK iguais).
_CHECK_ANTIGO = _USING


def _recriar(with_check: str) -> None:
    op.execute(f'DROP POLICY IF EXISTS {POLICY} ON "{TABELA}"')
    op.execute(
        f'CREATE POLICY {POLICY} ON "{TABELA}" USING ({_USING}) WITH CHECK ({with_check})'
    )


def upgrade() -> None:
    _recriar(_CHECK_NOVO)


def downgrade() -> None:
    _recriar(_CHECK_ANTIGO)
