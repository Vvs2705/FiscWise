"""SEC-M10 e SEC-B6: configuração insegura não sobe calada.

SEC-M10: sem ENVIRONMENT, a API caía em "development" e assinava tokens com
uma chave JWT fixa, escrita no código (qualquer um forjava sessão). Agora:
- não existe chave de desenvolvimento embutida: sem JWT_SECRET_KEY fora de
  produção, cada processo sorteia uma chave própria;
- fora de "test", segredo JWT com menos de 32 caracteres é recusado;
- no Cloud Run (variável K_SERVICE presente), o padrão é "production".

SEC-B6: em produção, CERT_ENCRYPTION_KEY é obrigatória e o segredo do 2FA
nunca é gravado em texto puro.
"""

from __future__ import annotations

import base64
import os

import pytest
from pydantic import ValidationError

from app.core import campo_cifrado
from app.core.config import Settings, settings
from app.main import chave_cofre_problema_em_producao

CHAVE_LONGA = "k" * 40
CHAVE_ANTIGA = "dev_secret_key_do_not_use_in_production_change_in_railway"


@pytest.fixture
def sem_env(monkeypatch):
    for nome in ("ENVIRONMENT", "JWT_SECRET_KEY", "K_SERVICE"):
        monkeypatch.delenv(nome, raising=False)
    return monkeypatch


# ── SEC-M10 ──────────────────────────────────────────────────────────────────

def test_sem_chave_em_dev_nao_usa_chave_embutida(sem_env):
    a = Settings(_env_file=None, ENVIRONMENT="development", JWT_SECRET_KEY="")
    b = Settings(_env_file=None, ENVIRONMENT="development", JWT_SECRET_KEY="")
    assert a.JWT_SECRET_KEY != CHAVE_ANTIGA
    assert "dev_secret" not in a.JWT_SECRET_KEY
    assert len(a.JWT_SECRET_KEY) >= 32
    # Sorteada por processo/instância: ninguém consegue prever.
    assert a.JWT_SECRET_KEY != b.JWT_SECRET_KEY


def test_chave_embutida_nao_existe_mais_no_codigo():
    import inspect

    import app.core.config as modulo

    assert CHAVE_ANTIGA not in inspect.getsource(modulo)


def test_chave_curta_recusada_fora_de_test(sem_env):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ENVIRONMENT="development", JWT_SECRET_KEY="curta")


def test_chave_curta_aceita_em_test(sem_env):
    s = Settings(_env_file=None, ENVIRONMENT="test", JWT_SECRET_KEY="curta")
    assert s.JWT_SECRET_KEY == "curta"


def test_chave_longa_aceita_em_dev(sem_env):
    s = Settings(_env_file=None, ENVIRONMENT="development", JWT_SECRET_KEY=CHAVE_LONGA)
    assert s.JWT_SECRET_KEY == CHAVE_LONGA


def test_chave_curta_em_producao_nao_derruba_import(sem_env):
    # Em produção o import não quebra (o /health responde); quem barra é o
    # lifespan (weak_production_secrets), já coberto em test_weak_secrets.py.
    s = Settings(_env_file=None, ENVIRONMENT="production", JWT_SECRET_KEY="curta")
    assert s.JWT_SECRET_KEY == "curta"


def test_sem_environment_fora_do_cloud_run_e_development(sem_env):
    assert Settings(_env_file=None, JWT_SECRET_KEY=CHAVE_LONGA).ENVIRONMENT == "development"


def test_sem_environment_no_cloud_run_e_production(sem_env):
    sem_env.setenv("K_SERVICE", "fiscwise-api")
    s = Settings(_env_file=None, JWT_SECRET_KEY=CHAVE_LONGA)
    assert s.ENVIRONMENT == "production"


def test_environment_explicito_vence_o_cloud_run(sem_env):
    sem_env.setenv("K_SERVICE", "fiscwise-api")
    sem_env.setenv("ENVIRONMENT", "staging")
    assert Settings(_env_file=None, JWT_SECRET_KEY=CHAVE_LONGA).ENVIRONMENT == "staging"


# ── SEC-B6 ───────────────────────────────────────────────────────────────────

def _chave_valida() -> str:
    return base64.b64encode(os.urandom(32)).decode()


def test_producao_sem_chave_do_cofre_e_problema(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "CERT_ENCRYPTION_KEY", "", raising=False)
    assert chave_cofre_problema_em_producao()


def test_producao_com_chave_invalida_e_problema(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "CERT_ENCRYPTION_KEY", "nao-e-base64!", raising=False)
    assert chave_cofre_problema_em_producao()
    curta = base64.b64encode(os.urandom(16)).decode()
    monkeypatch.setattr(settings, "CERT_ENCRYPTION_KEY", curta, raising=False)
    assert chave_cofre_problema_em_producao()


def test_producao_com_chave_valida_ok(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "CERT_ENCRYPTION_KEY", _chave_valida(), raising=False)
    assert chave_cofre_problema_em_producao() is None


def test_dev_sem_chave_do_cofre_nao_bloqueia(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "CERT_ENCRYPTION_KEY", "", raising=False)
    assert chave_cofre_problema_em_producao() is None


def test_producao_sem_chave_recusa_gravar_em_texto_puro(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "CERT_ENCRYPTION_KEY", "", raising=False)
    with pytest.raises(campo_cifrado.CifraIndisponivel):
        campo_cifrado.cifrar("JBSWY3DPEHPK3PXP", contexto="totp:x")


def test_dev_sem_chave_continua_gravando_como_antes(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "CERT_ENCRYPTION_KEY", "", raising=False)
    assert campo_cifrado.cifrar("JBSWY3DPEHPK3PXP", contexto="totp:x") == "JBSWY3DPEHPK3PXP"


def test_producao_com_chave_cifra(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "CERT_ENCRYPTION_KEY", _chave_valida(), raising=False)
    guardado = campo_cifrado.cifrar("JBSWY3DPEHPK3PXP", contexto="totp:x")
    assert guardado.startswith(campo_cifrado.PREFIXO)
    assert campo_cifrado.decifrar(guardado, contexto="totp:x") == "JBSWY3DPEHPK3PXP"
