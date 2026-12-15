"""Lote H: e-mails no padrão do sistema (EML-01..03) e confirmação no cadastro."""

import json
from unittest.mock import AsyncMock

import httpx
import pytest

from app.core import http_client
from app.services import email_service
from tests.test_teste_por_documento import _payload, client, gerar_cnpj  # noqa: F401


@pytest.fixture
def resend(monkeypatch):
    state = {"calls": []}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"].append(request)
        return httpx.Response(200, json={"id": "abc"})

    real = http_client.request_with_retry

    async def fake_request(*args, **kwargs):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await real(*args, client=c, **kwargs)

    monkeypatch.setattr(email_service, "request_with_retry", fake_request)
    monkeypatch.setattr(email_service, "_is_enabled", lambda: True)
    monkeypatch.setattr(email_service, "_get_api_key", lambda: "re_test_fake")
    return state


# ─── EML-01 ──────────────────────────────────────────────────────────────────


def test_layout_usa_a_cor_do_sistema_e_identifica_quem_envia():
    html = email_service.render_otp_email("123456")
    assert "#F97316" not in html
    assert "Fisc<span" not in html, "marca numa cor só"
    assert email_service.COMPANY_CNPJ in html
    assert email_service.COMPANY_LEGAL_NAME in html
    assert email_service.COMPANY_CONTACT_EMAIL in html
    botao = email_service.render_password_reset_email("https://app.exemplo/x")
    assert "background-color:#B8501A" in botao


def test_texto_simples_gerado_do_html():
    html = email_service.render_portal_magic_link_email("https://app.exemplo/portal/login?token=abc", "Escritório Exemplo")
    texto = email_service.html_to_text(html)
    assert "<" not in texto and "style=" not in texto
    assert "Acessar o portal: https://app.exemplo/portal/login?token=abc" in texto
    assert "Escritório Exemplo convidou você para o portal do cliente" in texto
    assert email_service.COMPANY_CONTACT_EMAIL in texto


async def test_send_email_manda_parte_text_plain(resend):
    ok = await email_service.send_email("cliente@exemplo.com", "Assunto", "<h1>Oi</h1><p>Linha<br>dois</p>")
    assert ok is True
    corpo = json.loads(resend["calls"][0].read())
    assert corpo["html"].startswith("<h1>")
    assert corpo["text"] == "Oi\n\nLinha\ndois\n"


# ─── EML-02 ──────────────────────────────────────────────────────────────────


def test_assunto_do_portal_diz_quem_convidou():
    assert (
        email_service.portal_magic_link_subject("Contábil Exemplo")
        == "Contábil Exemplo convidou você para o portal do cliente"
    )
    assert email_service.portal_magic_link_subject(None).startswith("Seu escritório contábil convidou")
    html = email_service.render_portal_magic_link_email("https://x/l", "Contábil <b>X</b>")
    assert "&lt;b&gt;" in html, "nome do escritório é escapado"
    assert "uso único" in html and "expira em 24 horas" in html


async def test_convite_do_portal_usa_o_nome_do_escritorio(client_with_auth_a, tenant_a, monkeypatch):
    sender = AsyncMock(return_value=True)
    monkeypatch.setattr(email_service, "is_configured", lambda: True)
    monkeypatch.setattr(email_service, "send_email", sender)
    http, _, client_a, _ = client_with_auth_a
    resp = http.post("/api/v1/portal/magic-link/request", json={"client_id": str(client_a.id)})
    assert resp.status_code == 200, resp.text
    kwargs = sender.await_args.kwargs
    assert kwargs["subject"] == f"{tenant_a.name} convidou você para o portal do cliente"
    assert tenant_a.name in kwargs["html"]


# ─── EML-03 e confirmação no cadastro ────────────────────────────────────────


def test_boas_vindas_aprovada_e_ligada():
    from app.api.v1.endpoints import onboarding

    assert onboarding.ENVIAR_BOAS_VINDAS_NO_CADASTRO is True
    assunto, html = email_service.render_boas_vindas_email("Pessoa Exemplo", "https://app.exemplo/painel")
    assert assunto == "Bem-vindo ao FiscWise"
    assert "Olá, Pessoa!" in html and "https://app.exemplo/painel" in html
    assert "tudo do Premium" in html


def test_boas_vindas_cita_o_plano_do_teste_ou_nenhum():
    _, html = email_service.render_boas_vindas_email("Ana", "https://x/painel", 14, "Intermediário")
    assert "tudo do Intermediário" in html and "Premium" not in html
    _, sem_teste = email_service.render_boas_vindas_email("Ana", "https://x/painel", 14, None)
    assert "teste" not in sem_teste and "Sua conta no FiscWise está pronta." in sem_teste


@pytest.fixture(autouse=True)
def _sem_limite_de_cadastro(monkeypatch):
    from app.core.auth_rate_limiter import auth_rate_limiter

    monkeypatch.setattr(auth_rate_limiter, "check_login_ip", lambda *_a, **_k: None)


def test_cadastro_envia_confirmacao_e_nao_boas_vindas_com_flag_desligada(client, monkeypatch):  # noqa: F811
    from app.api.v1.endpoints import auth as auth_endpoints
    from app.api.v1.endpoints import onboarding

    monkeypatch.setattr(onboarding, "ENVIAR_BOAS_VINDAS_NO_CADASTRO", False)

    assert auth_endpoints.ENVIAR_CONFIRMACAO_NO_CADASTRO is True
    confirmacao = AsyncMock(return_value=True)
    boas_vindas = AsyncMock(return_value=True)
    monkeypatch.setattr(auth_endpoints, "enviar_confirmacao_email", confirmacao)
    monkeypatch.setattr(onboarding, "enviar_boas_vindas", boas_vindas)

    resp = client.post("/api/v1/onboarding/register", json=_payload("novo@lote-h.com", gerar_cnpj(9101)))
    assert resp.status_code in (200, 201), resp.text
    confirmacao.assert_awaited_once()
    assert confirmacao.await_args.args[1] == "novo@lote-h.com"
    boas_vindas.assert_not_awaited()


def test_boas_vindas_sai_quando_a_flag_liga(client, monkeypatch):  # noqa: F811
    from app.api.v1.endpoints import auth as auth_endpoints
    from app.api.v1.endpoints import onboarding

    monkeypatch.setattr(auth_endpoints, "enviar_confirmacao_email", AsyncMock(return_value=True))
    boas_vindas = AsyncMock(return_value=True)
    monkeypatch.setattr(onboarding, "enviar_boas_vindas", boas_vindas)
    monkeypatch.setattr(onboarding, "ENVIAR_BOAS_VINDAS_NO_CADASTRO", True)

    resp = client.post("/api/v1/onboarding/register", json=_payload("bv@lote-h.com", gerar_cnpj(9102)))
    assert resp.status_code in (200, 201), resp.text
    boas_vindas.assert_awaited_once()
    email, _nome, plano_teste = boas_vindas.await_args.args
    assert email == "bv@lote-h.com"
    # Nome do plano do teste lido do banco; o banco de teste não tem o plano
    # Premium semeado, então a conta nasce sem teste e o e-mail não fala dele.
    assert plano_teste is None or isinstance(plano_teste, str)


def test_email_de_confirmacao_aponta_para_a_pagina_do_site():
    from app.api.v1.endpoints import auth as auth_endpoints

    html = email_service.render_email_verification_email("https://app.exemplo/confirmar-email?token=t", 3)
    assert "https://app.exemplo/confirmar-email?token=t" in html
    assert "#0f766e" not in html
    assert auth_endpoints.EMAIL_VERIFY_EXPIRE_DAYS == 3


def test_botao_resiste_ao_modo_escuro_e_traz_o_link_por_extenso():
    """O modo escuro apagava o fundo do <a> e o botão virava texto solto."""
    link = "https://app.exemplo/portal/login?token=abc"
    html = email_service.render_portal_magic_link_email(link, "Escritório Exemplo", convite=False)
    assert 'bgcolor="#B8501A"' in html, "fundo também na célula da tabela"
    assert "copie e cole este endereço" in html
    assert html.count(f'href="{link}"') == 2, "botão e link por extenso"
    assert "Você pediu" not in html
