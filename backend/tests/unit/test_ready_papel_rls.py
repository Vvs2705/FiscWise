"""SEC-B15: /ready alerta quando o usuário do banco ignora a RLS.

FORCE ROW LEVEL SECURITY não vale para papel com rolsuper ou rolbypassrls:
se a API conectar com um desses, o isolamento por escritório no banco some
sem ninguém perceber. Em produção o /ready registra um alerta CRITICAL
(vai para o Sentry); a resposta pública não muda e o deploy não cai.
"""

from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient

import app.main as main_mod
from app.core.config import settings


class _Resultado:
    def __init__(self, linha):
        self._linha = linha

    def first(self):
        return self._linha


class _Sessao:
    def __init__(self, papel):
        self.papel = papel
        self.consultas: list[str] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def get_bind(self):
        class _D:
            name = "postgresql"

        class _B:
            dialect = _D()

        return _B()

    async def execute(self, stmt, *a, **k):
        sql = str(stmt)
        self.consultas.append(sql)
        if "pg_roles" in sql:
            if isinstance(self.papel, Exception):
                raise self.papel
            return _Resultado(self.papel)
        return _Resultado((1,))


def _ready(monkeypatch, papel, ambiente):
    sessao = _Sessao(papel)
    monkeypatch.setattr(main_mod, "get_sessionmaker", lambda: (lambda: sessao))
    monkeypatch.setattr(settings, "ENVIRONMENT", ambiente)
    return TestClient(main_mod.app).get("/ready"), sessao


@pytest.mark.parametrize("papel", [(True, False), (False, True)])
def test_producao_com_papel_que_ignora_rls_alerta(monkeypatch, caplog, papel):
    with caplog.at_level(logging.CRITICAL):
        resp, _ = _ready(monkeypatch, papel, "production")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ready"}
    assert any("RLS" in r.getMessage() for r in caplog.records if r.levelno == logging.CRITICAL)


def test_producao_com_papel_comum_nao_alerta(monkeypatch, caplog):
    with caplog.at_level(logging.CRITICAL):
        resp, sessao = _ready(monkeypatch, (False, False), "production")
    assert resp.status_code == 200
    assert any("pg_roles" in c for c in sessao.consultas)
    assert not [r for r in caplog.records if r.levelno == logging.CRITICAL]


def test_dev_nao_consulta_papel(monkeypatch):
    resp, sessao = _ready(monkeypatch, (True, True), "development")
    assert resp.status_code == 200
    assert not any("pg_roles" in c for c in sessao.consultas)


def test_falha_na_consulta_do_papel_nao_derruba_ready(monkeypatch):
    resp, _ = _ready(monkeypatch, RuntimeError("sem permissão"), "production")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ready"}
