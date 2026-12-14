"""Plano Essencial (R$ 79, faixa de entrada): nível e acessos.

Fica acima do Gratuito (não é conta só leitura) e abaixo do Intermediário (sem
IA). Portal e PDF ficam de fora pelas flags do plano na migração e1essencial1.
"""

import importlib.util
import pathlib
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.core.plan_access import (
    PLAN_ENTERPRISE,
    PLAN_ESSENCIAL,
    PLAN_FREE,
    PLAN_INTERMEDIARIO,
    PLAN_PREMIUM,
    acesso_expirado,
    has_plan,
    plan_has_feature,
    require_plan,
)


def test_essencial_entre_gratuito_e_intermediario():
    assert has_plan(PLAN_ESSENCIAL, PLAN_ESSENCIAL)
    assert has_plan(PLAN_ESSENCIAL, PLAN_FREE)
    assert not has_plan(PLAN_ESSENCIAL, PLAN_INTERMEDIARIO)
    assert has_plan(PLAN_INTERMEDIARIO, PLAN_ESSENCIAL)
    assert has_plan(PLAN_PREMIUM, PLAN_INTERMEDIARIO)
    assert has_plan(PLAN_ENTERPRISE, PLAN_PREMIUM)
    # Planos anuais antigos mantêm o nível de antes.
    assert has_plan("intermediario_anual", PLAN_INTERMEDIARIO)
    assert not has_plan("intermediario_anual", PLAN_PREMIUM)
    assert has_plan("premium_anual", PLAN_PREMIUM)


def test_essencial_nao_usa_ia():
    with pytest.raises(HTTPException) as exc:
        require_plan(PLAN_ESSENCIAL, PLAN_INTERMEDIARIO, "Chat com assistente fiscal")
    assert exc.value.status_code == 403
    assert "Intermediário" in exc.value.detail


def test_essencial_ativo_nao_fica_so_leitura():
    sub = SimpleNamespace(status="active", trial_ends_at=None, current_period_end=None,
                          billing_provider="mercadopago", billing_cycle="mensal")
    tenant = SimpleNamespace(plan_slug=PLAN_ESSENCIAL, subscription=sub)
    assert acesso_expirado(tenant) is False


def _migracao():
    caminho = pathlib.Path(__file__).resolve().parents[1] / "alembic" / "versions" / "e1essencial1_plano_essencial.py"
    spec = importlib.util.spec_from_file_location("e1essencial1", caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_migracao_define_limites_e_flags():
    mod = _migracao()
    sql = []
    mod.op = SimpleNamespace(execute=sql.append)
    mod.upgrade()
    texto = " ".join(sql)
    assert "'essencial'" in texto and "79.00" in texto
    assert '"portal_cliente": false' in texto
    assert '"pdf_export": false' in texto
    assert '"obrigacoes": true' in texto
    assert mod.down_revision == "t1troca1"


def test_flags_do_essencial_barram_portal():
    plano = SimpleNamespace(features={"calculator": True, "ai_chat": False, "pdf_export": False,
                                      "portal_cliente": False, "obrigacoes": True})
    assert plan_has_feature(plano, "obrigacoes")
    assert not plan_has_feature(plano, "portal_cliente")
