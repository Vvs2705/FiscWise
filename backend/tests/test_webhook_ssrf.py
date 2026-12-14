"""Webhook de saída: anti-SSRF na criação, na edição e em cada entrega (SEC-A5),
só dono/admin mexe em /developer (SEC-B5), log sem texto de exceção e sessão
de segundo plano com o escritório definido (SEC-B12, parte do webhook)."""

import uuid
from unittest.mock import MagicMock

import httpx
import pytest
from sqlalchemy import select

from app.core import safe_http
from app.core.security import create_access_token
from app.models.api_webhooks import WebhookDeliveryLog, WebhookSubscription
from app.models.user import UserRole
from app.services import webhook_service

INTERNOS = {"interno.exemplo.com": ["10.0.0.7"], "metadados.exemplo.com": ["169.254.169.254"]}


@pytest.fixture
def dns(monkeypatch):
    """Resolvedor controlado pelo teste: host → lista de IPs (padrão: público)."""
    tabela = dict(INTERNOS)
    chamadas = []

    async def _resolve(host):
        chamadas.append(host)
        resp = tabela.get(host, ["93.184.216.34"])
        return resp() if callable(resp) else resp

    monkeypatch.setattr(safe_http, "resolve_host", _resolve)
    return tabela, chamadas


class _FakeHttp:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.kwargs = kwargs
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, content=None, headers=None, extensions=None):
        self.calls.append({"url": url, "headers": headers, "extensions": extensions})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        resp = MagicMock()
        resp.status_code = r
        resp.text = "ok"
        return resp


@pytest.fixture
def no_sleep(monkeypatch):
    async def _s(_):
        return None

    monkeypatch.setattr(webhook_service, "_sleep", _s)


# ── validação da URL (sem rede) ──────────────────────────────────────────────

@pytest.mark.parametrize("url,motivo", [
    ("http://exemplo.com/h", "https"),
    ("https://exemplo.com:8443/h", "porta"),
    ("https://user:pw@exemplo.com/h", "inválida"),
    ("https://localhost/h", "interno"),
    ("https://servico.internal/h", "interno"),
    ("https://intranet/h", "interno"),
    ("https://127.0.0.1/h", "privado"),
    ("https://169.254.169.254/latest/meta-data", "privado"),
    ("https://[::1]/h", "privado"),
    ("https://[::ffff:10.0.0.1]/h", "privado"),
])
def test_sintaxe_recusada(url, motivo):
    with pytest.raises(safe_http.UnsafeURL, match=motivo):
        safe_http.check_url_syntax(url)


async def test_resolucao_recusa_nome_que_aponta_para_ip_interno(dns):
    with pytest.raises(safe_http.UnsafeURL, match="privado"):
        await safe_http.resolve_public_ips("https://interno.exemplo.com/x")


async def test_resolucao_recusa_se_qualquer_ip_for_interno(dns):
    dns[0]["misto.exemplo.com"] = ["93.184.216.34", "10.1.2.3"]
    with pytest.raises(safe_http.UnsafeURL):
        await safe_http.resolve_public_ips("https://misto.exemplo.com/x")


def test_pinned_conecta_no_ip_e_mantem_nome_no_host_e_sni():
    url, headers, ext = safe_http.pinned("https://Hooks.Exemplo.com/a/b?x=1", "93.184.216.34")
    assert url == "https://93.184.216.34/a/b?x=1"
    assert headers == {"Host": "hooks.exemplo.com"}
    assert ext == {"sni_hostname": "hooks.exemplo.com"}
    url6, _, _ = safe_http.pinned("https://h.exemplo.com/", "2606:2800:220:1::1")
    assert url6 == "https://[2606:2800:220:1::1]/"


# ── criação e edição pela API ────────────────────────────────────────────────

@pytest.mark.parametrize("url", [
    "http://exemplo.com/h",
    "https://169.254.169.254/latest/meta-data",
    "https://interno.exemplo.com/h",
    "https://exemplo.com:6379/h",
])
async def test_criar_webhook_para_destino_interno_da_422(client_with_auth_a, dns, url):
    c, _, _, db = client_with_auth_a
    r = c.post("/api/v1/developer/webhooks", json={"url": url, "events": ["client.created"]})
    assert r.status_code == 422, r.text
    assert not (await db.execute(select(WebhookSubscription))).scalars().all()


async def test_editar_webhook_para_destino_interno_da_422(client_with_auth_a, dns):
    c, _, _, db = client_with_auth_a
    sub = c.post("/api/v1/developer/webhooks", json={
        "url": "https://hooks.exemplo.com/h", "events": ["client.created"],
    }).json()
    for url in ("https://interno.exemplo.com/h", "https://10.0.0.1/h"):
        r = c.put(f"/api/v1/developer/webhooks/{sub['id']}", json={"url": url})
        assert r.status_code == 422, r.text
    db.expire_all()
    guardado = (await db.execute(select(WebhookSubscription))).scalar_one()
    assert guardado.url == "https://hooks.exemplo.com/h"


# ── entrega ──────────────────────────────────────────────────────────────────

async def _sub(db, tenant_id, url="https://hooks.exemplo.com/h"):
    sub = WebhookSubscription(
        id=uuid.uuid4(), tenant_id=tenant_id, url=url,
        secret=webhook_service.encrypt_secret("whsec_x"), events=["client.created"], is_active=True,
    )
    db.add(sub)
    await db.commit()
    return sub


async def _logs(db):
    db.expire_all()
    return list((await db.execute(select(WebhookDeliveryLog))).scalars().all())


async def test_entrega_conecta_no_ip_validado(test_db, tenant_a, dns, no_sleep, monkeypatch):
    await _sub(test_db, tenant_a.id)
    fake = _FakeHttp([200])
    monkeypatch.setattr(webhook_service.httpx, "AsyncClient", fake)
    await webhook_service.dispatch_event(test_db, tenant_a.id, "client.created", {})
    await webhook_service.wait_for_deliveries()
    call = fake.calls[0]
    assert call["url"] == "https://93.184.216.34/h"
    assert call["headers"]["Host"] == "hooks.exemplo.com"
    assert call["extensions"] == {"sni_hostname": "hooks.exemplo.com"}
    assert fake.kwargs["follow_redirects"] is False


async def test_entrega_recusa_dns_que_virou_interno(test_db, tenant_a, dns, no_sleep, monkeypatch):
    """Assinatura antiga (ou DNS que mudou depois da criação) não chega à rede interna."""
    await _sub(test_db, tenant_a.id, url="https://hooks.exemplo.com/h")
    dns[0]["hooks.exemplo.com"] = ["169.254.169.254"]
    fake = _FakeHttp([200])
    monkeypatch.setattr(webhook_service.httpx, "AsyncClient", fake)
    await webhook_service.dispatch_event(test_db, tenant_a.id, "client.created", {})
    await webhook_service.wait_for_deliveries()
    assert fake.calls == []
    logs = await _logs(test_db)
    assert len(logs) == 1 and not logs[0].success
    assert "recusado" in logs[0].response_body


async def test_entrega_legada_com_url_http_nao_sai(test_db, tenant_a, dns, no_sleep, monkeypatch):
    await _sub(test_db, tenant_a.id, url="http://10.0.0.1:8080/admin")
    fake = _FakeHttp([200])
    monkeypatch.setattr(webhook_service.httpx, "AsyncClient", fake)
    await webhook_service.dispatch_event(test_db, tenant_a.id, "client.created", {})
    await webhook_service.wait_for_deliveries()
    assert fake.calls == []


async def test_log_nao_guarda_texto_da_excecao(test_db, tenant_a, dns, no_sleep, monkeypatch):
    await _sub(test_db, tenant_a.id)
    erro = httpx.ConnectError("detalhe interno 10.0.0.9:5432 connection refused")
    fake = _FakeHttp([erro, erro, erro, erro])
    monkeypatch.setattr(webhook_service.httpx, "AsyncClient", fake)
    await webhook_service.dispatch_event(test_db, tenant_a.id, "client.created", {})
    await webhook_service.wait_for_deliveries()
    for log in await _logs(test_db):
        assert "ConnectError" in log.response_body
        assert "10.0.0.9" not in log.response_body and "refused" not in log.response_body


async def test_log_da_entrega_define_o_escritorio_na_sessao(test_db, tenant_a, dns, no_sleep, monkeypatch):
    definidos = []

    async def _set(db, tenant_id):
        definidos.append(tenant_id)

    monkeypatch.setattr("app.core.deps._set_current_tenant_context", _set)
    await _sub(test_db, tenant_a.id)
    monkeypatch.setattr(webhook_service.httpx, "AsyncClient", _FakeHttp([200]))
    await webhook_service.dispatch_event(test_db, tenant_a.id, "client.created", {})
    await webhook_service.wait_for_deliveries()
    assert definidos == [tenant_a.id]


# ── SEC-B5: só dono ou admin ─────────────────────────────────────────────────

@pytest.mark.parametrize("papel", [UserRole.MEMBER])
@pytest.mark.parametrize("metodo,rota,corpo", [
    ("GET", "/api/v1/developer/api-keys", None),
    ("POST", "/api/v1/developer/api-keys", {"name": "Chave"}),
    ("GET", "/api/v1/developer/webhooks", None),
    ("POST", "/api/v1/developer/webhooks", {"url": "https://hooks.exemplo.com/h", "events": ["client.created"]}),
    ("GET", "/api/v1/developer/webhooks/logs", None),
    ("GET", "/api/v1/developer/webhooks/events", None),
])
async def test_membro_nao_acessa_developer(client_with_auth_a, test_db, papel, metodo, rota, corpo):
    c, user_a, _, _ = client_with_auth_a
    user_a.role = papel
    await test_db.commit()
    token = create_access_token(user_id=str(user_a.id), tenant_id=str(user_a.tenant_id), role=papel.value)
    c.headers.update({"Authorization": f"Bearer {token}"})
    r = c.request(metodo, rota, json=corpo)
    assert r.status_code == 403, r.text


async def test_admin_acessa_developer(client_with_auth_a, test_db):
    c, user_a, _, _ = client_with_auth_a
    user_a.role = UserRole.ADMIN
    await test_db.commit()
    token = create_access_token(user_id=str(user_a.id), tenant_id=str(user_a.tenant_id), role="admin")
    c.headers.update({"Authorization": f"Bearer {token}"})
    assert c.get("/api/v1/developer/webhooks").status_code == 200
