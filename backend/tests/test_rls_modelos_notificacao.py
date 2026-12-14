"""SEC-B14: com escritório no contexto, não se grava modelo de notificação global.

Roda só no CI (RUN_PG_RLS=1, PostgreSQL migrado até o head), com um role sem
BYPASSRLS, como test_rls_postgres.py.
"""

import os
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.models.tenant import Tenant

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_PG_RLS") != "1", reason="só no CI com PostgreSQL migrado"
)

PROBE = "rls_probe_modelos"

_INSERT = (
    "INSERT INTO notification_templates (id, tenant_id, channel, name, body) "
    "VALUES (:id, :t, 'email', :nome, 'corpo')"
)


async def test_escritorio_nao_grava_modelo_global():
    admin_url = make_url(os.environ["DATABASE_URL"])
    admin = create_async_engine(admin_url)
    async with admin.begin() as c:
        await c.execute(
            text(
                f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{PROBE}') "
                f"THEN CREATE ROLE {PROBE} LOGIN PASSWORD '{PROBE}' NOBYPASSRLS; END IF; END $$"
            )
        )
        await c.execute(text(f"GRANT USAGE ON SCHEMA public TO {PROBE}"))
        await c.execute(text(f"GRANT SELECT, INSERT, UPDATE ON notification_templates TO {PROBE}"))

    ta = uuid.uuid4()
    global_id = uuid.uuid4()
    async with AsyncSession(admin) as s:
        s.add(Tenant(id=ta, name="Escritório A"))
        await s.commit()
    async with admin.begin() as c:
        await c.execute(text(_INSERT), {"id": global_id, "t": None, "nome": "Global (teste)"})

    probe = create_async_engine(admin_url.set(username=PROBE, password=PROBE))
    try:
        async with probe.connect() as c:
            await c.execute(
                text("SELECT set_config('app.current_tenant_id', :t, false)"), {"t": str(ta)}
            )
            # Lê o modelo global.
            vistos = (
                await c.execute(
                    text("SELECT id FROM notification_templates WHERE id = :id"), {"id": global_id}
                )
            ).scalars().all()

            # Grava modelo do próprio escritório.
            proprio = uuid.uuid4()
            async with c.begin_nested():
                await c.execute(text(_INSERT), {"id": proprio, "t": ta, "nome": "Do escritório"})

            # Não cria modelo global.
            criou_global = True
            try:
                async with c.begin_nested():
                    await c.execute(text(_INSERT), {"id": uuid.uuid4(), "t": None, "nome": "Invasão"})
            except Exception:
                criou_global = False

            # Não transforma o próprio modelo em global.
            virou_global = True
            try:
                async with c.begin_nested():
                    await c.execute(
                        text("UPDATE notification_templates SET tenant_id = NULL WHERE id = :id"),
                        {"id": proprio},
                    )
            except Exception:
                virou_global = False
            await c.rollback()

        assert vistos == [global_id]
        assert criou_global is False
        assert virou_global is False
    finally:
        await probe.dispose()
        async with admin.begin() as c:
            await c.execute(
                text("DELETE FROM notification_templates WHERE id = :g OR tenant_id = :t"),
                {"g": global_id, "t": ta},
            )
            await c.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": ta})
        await admin.dispose()
