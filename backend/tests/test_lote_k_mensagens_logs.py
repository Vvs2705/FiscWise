"""Lote K: mensagens da API em português e dados pessoais fora dos logs.

SEG-02: nenhum ``detail=`` em inglês e nenhum ``detail=str(exc)`` (texto de
exceção vai para o log; o usuário recebe texto fixo em português).
SEG-03: e-mail, telefone e CPF/CNPJ nunca vão inteiros para o log.
"""

from __future__ import annotations

import ast
import logging
import pathlib
import re

import httpx
import pytest

from app.core import http_client
from app.core.log_seguro import mask_documento, mask_email, mask_emails_no_texto, mask_phone
from app.services import email_service

APP_DIR = pathlib.Path(__file__).resolve().parents[1] / "app"

# Palavras que só aparecem em mensagem escrita em inglês.
_INGLES = re.compile(
    r"\b(not found|invalid|only|failed|must|could not|cannot|does not|has been|"
    r"has expired|already exists|missing|not authenticated|unauthorized|"
    r"is disabled|are disabled|please|error|unable|no \w+ (found|uploaded)|"
    r"successfully|not configured|misconfigured|inactive|rejected|unavailable|"
    r"the|for|this|with|your|and|has|not|is|are|be|can|of|to|yet|record)\b",
    re.IGNORECASE,
)


def _arquivos_app():
    for caminho in sorted(APP_DIR.rglob("*.py")):
        if "/tests/" in caminho.as_posix():
            continue
        yield caminho, ast.parse(caminho.read_text(encoding="utf-8"))


def _texto_literal(no: ast.AST) -> str | None:
    """Parte literal de uma string ou f-string (as variáveis viram espaço)."""
    if isinstance(no, ast.Constant) and isinstance(no.value, str):
        return no.value
    if isinstance(no, ast.JoinedStr):
        return " ".join(
            v.value for v in no.values if isinstance(v, ast.Constant) and isinstance(v.value, str)
        )
    return None


def _mensagens_ao_usuario():
    """(arquivo:linha, nó) de todo detail=... e de todo {"detail": ...}."""
    for caminho, arvore in _arquivos_app():
        rel = caminho.relative_to(APP_DIR.parent)
        for no in ast.walk(arvore):
            if isinstance(no, ast.keyword) and no.arg == "detail":
                yield f"{rel}:{no.value.lineno}", no.value
            elif isinstance(no, ast.Dict):
                for chave, valor in zip(no.keys, no.values):
                    if isinstance(chave, ast.Constant) and chave.value == "detail":
                        yield f"{rel}:{valor.lineno}", valor


def _constantes_de_modulo():
    """Constantes de texto no nível do módulo (ex.: _ERRO = "...") usadas em detail=."""
    for caminho, arvore in _arquivos_app():
        rel = caminho.relative_to(APP_DIR.parent)
        for no in arvore.body:
            if isinstance(no, ast.Assign) and len(no.targets) == 1 and isinstance(no.targets[0], ast.Name):
                nome = no.targets[0].id
                if ("DETAIL" in nome.upper() or nome.startswith("_ERRO") or "INVALID" in nome.upper()
                        or "FAILED" in nome.upper()):
                    texto = _texto_literal(no.value)
                    if texto:
                        yield f"{rel}:{no.lineno}", texto


def test_nenhuma_mensagem_ao_usuario_em_ingles():
    achados = []
    for onde, valor in _mensagens_ao_usuario():
        texto = _texto_literal(valor)
        if texto and _INGLES.search(texto):
            achados.append(f"{onde}: {texto!r}")
    for onde, texto in _constantes_de_modulo():
        if _INGLES.search(texto):
            achados.append(f"{onde}: {texto!r}")
    assert not achados, "Mensagens em inglês na API:\n" + "\n".join(achados)


def test_nenhum_detail_repassa_texto_de_excecao():
    """detail=str(exc) ou f"...{exc}" expõe texto interno (URL, nome de variável, provedor)."""
    achados = []
    for onde, valor in _mensagens_ao_usuario():
        for no in ast.walk(valor):
            if (
                isinstance(no, ast.Call)
                and isinstance(no.func, ast.Name)
                and no.func.id in {"str", "repr"}
                and no.args
                and isinstance(no.args[0], ast.Name)
                and no.args[0].id in {"exc", "e", "err", "error", "ex"}
            ):
                achados.append(onde)
            elif isinstance(no, ast.FormattedValue) and isinstance(no.value, ast.Name) and no.value.id in {
                "exc", "e", "err", "error", "ex"
            }:
                achados.append(onde)
    assert not achados, "detail com texto de exceção:\n" + "\n".join(sorted(set(achados)))


# ── SEG-03: máscaras ─────────────────────────────────────────────────────────


def test_mask_email():
    assert mask_email("joao.silva@exemplo.com") == "j***@exemplo.com"
    assert mask_email("A@Exemplo.COM") == "A***@exemplo.com"
    assert mask_email("") == "***"
    assert mask_email(None) == "***"
    assert mask_email("sem-arroba") == "***"


def test_mask_phone_e_documento():
    assert mask_phone("+55 11 98765-4321") == "***4321"
    assert mask_phone("123") == "***"
    assert mask_documento("11.222.333/0001-81") == "***0181"
    assert mask_documento(None) == "***"
    assert mask_emails_no_texto("falhou para Ana.B@Exemplo.com.br hoje") == "falhou para A***@exemplo.com.br hoje"


_DADO_PESSOAL = re.compile(
    r"email|phone|telefone|celular|cnpj|cpf|\bto\b|contribuinte_doc|documento\b", re.IGNORECASE
)
_MASCARAS = {"mask_email", "mask_phone", "mask_documento", "mask_emails_no_texto"}


def _argumento_mascarado(no: ast.AST) -> bool:
    return isinstance(no, ast.Call) and isinstance(no.func, ast.Name) and no.func.id in _MASCARAS


def test_logs_nao_recebem_dado_pessoal_sem_mascara():
    """Varre logger.*(...) no app: argumento com e-mail, telefone ou documento passa por mask_*."""
    achados = []
    for caminho, arvore in _arquivos_app():
        rel = caminho.relative_to(APP_DIR.parent)
        for no in ast.walk(arvore):
            if not (
                isinstance(no, ast.Call)
                and isinstance(no.func, ast.Attribute)
                and no.func.attr in {"debug", "info", "warning", "error", "exception", "critical"}
                and isinstance(no.func.value, ast.Name)
                and no.func.value.id in {"logger", "logging", "log", "_logger"}
            ):
                continue
            candidatos = list(no.args[1:])
            if no.args and isinstance(no.args[0], ast.JoinedStr):
                candidatos += [v.value for v in no.args[0].values if isinstance(v, ast.FormattedValue)]
            for arg in candidatos:
                if _argumento_mascarado(arg):
                    continue
                if _DADO_PESSOAL.search(ast.unparse(arg)):
                    achados.append(f"{rel}:{no.lineno}: {ast.unparse(arg)}")
    assert not achados, "Log com dado pessoal sem máscara:\n" + "\n".join(achados)


# ── SEG-03: e-mail transacional (caplog) ─────────────────────────────────────

_DESTINO = "fulano.de.tal@exemplo.com"


@pytest.fixture
def resend(monkeypatch):
    state = {"responses": []}

    def handler(request: httpx.Request) -> httpx.Response:
        resposta = state["responses"].pop(0)
        if isinstance(resposta, Exception):
            raise resposta
        return resposta

    real = http_client.request_with_retry

    async def fake_request(*args, **kwargs):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await real(*args, client=c, **kwargs)

    async def no_sleep(_):
        return None

    monkeypatch.setattr(email_service, "request_with_retry", fake_request)
    monkeypatch.setattr(http_client, "_sleep", no_sleep)
    monkeypatch.setattr(email_service, "_is_enabled", lambda: True)
    monkeypatch.setattr(email_service, "_get_api_key", lambda: "re_test_fake")
    return state


def _sem_email_inteiro(caplog):
    registros = [r.getMessage() for r in caplog.records]
    assert registros, "esperava ao menos um log"
    assert all(_DESTINO not in m for m in registros), registros
    assert any("f***@exemplo.com" in m for m in registros), registros


async def test_log_de_email_enviado_mascara_destinatario(resend, caplog):
    resend["responses"] = [httpx.Response(200, json={"id": "abc"})]
    with caplog.at_level(logging.INFO, logger=email_service.logger.name):
        assert await email_service.send_email(_DESTINO, "Assunto", "<p>oi</p>") is True
    _sem_email_inteiro(caplog)


async def test_log_de_email_recusado_mascara_destinatario(resend, caplog):
    resend["responses"] = [httpx.Response(422, json={"message": f"invalid to {_DESTINO}"})]
    with caplog.at_level(logging.INFO, logger=email_service.logger.name):
        assert await email_service.send_email(_DESTINO, "Assunto", "<p>oi</p>") is False
    _sem_email_inteiro(caplog)


async def test_log_de_email_sem_provedor_mascara_destinatario(monkeypatch, caplog):
    monkeypatch.setattr(email_service, "_is_enabled", lambda: False)
    with caplog.at_level(logging.INFO, logger=email_service.logger.name):
        assert await email_service.send_email(_DESTINO, "Assunto", "<p>oi</p>") is False
    _sem_email_inteiro(caplog)
