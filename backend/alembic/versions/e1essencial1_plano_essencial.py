"""Plano Essencial (R$ 79): faixa de entrada abaixo do Intermediário.

Decisão do dono em 14/12/2026, depois da pesquisa de mercado: três faixas pagas
(Essencial, Intermediário, Premium) mais o Enterprise sob consulta.

Essencial: até 20 clientes, 2 usuários, 50 documentos por cliente, calendário de
obrigações e calculadora; sem portal do cliente, sem IA e sem PDF (são o motivo
para subir ao Intermediário).

Só acrescenta uma linha em plans; nenhum escritório muda de plano. Volta: a
linha fica inativa (some da vitrine) em vez de ser apagada, porque algum
escritório pode já estar nela.

Revision ID: e1essencial1
Revises: t1troca1
Create Date: 2026-12-14
"""

from alembic import op

revision = "e1essencial1"
down_revision = "t1troca1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO plans (
            id, slug, name, description, price_monthly,
            max_clients, max_users, max_ai_calls_month, max_documents_per_client,
            features, active
        )
        VALUES (
            gen_random_uuid(),
            'essencial',
            'Essencial',
            'Para escritórios pequenos: calendário de obrigações, Foco do dia e cofre de certificados.',
            79.00,
            20,
            2,
            0,
            50,
            '{"calculator": true, "ai_chat": false, "pdf_export": false, "portal_cliente": false, "obrigacoes": true}'::jsonb,
            true
        )
        ON CONFLICT (slug) DO UPDATE SET
            name = EXCLUDED.name,
            description = EXCLUDED.description,
            price_monthly = EXCLUDED.price_monthly,
            max_clients = EXCLUDED.max_clients,
            max_users = EXCLUDED.max_users,
            max_ai_calls_month = EXCLUDED.max_ai_calls_month,
            max_documents_per_client = EXCLUDED.max_documents_per_client,
            features = EXCLUDED.features,
            active = true
        """
    )


def downgrade() -> None:
    op.execute("UPDATE plans SET active = false WHERE slug = 'essencial'")
