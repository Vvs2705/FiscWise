"""WhatsApp: download da mídia no IP já validado (SEC-B19), media_url só https
(SEC-B17) e segredo do webhook por escritório, sem telefone no log (SEG-04)."""

import hashlib
import hmac
import logging
import uuid

import httpx
import pytest

from app.core.config import settings
from app.services import whatsapp_service as wa

PDF = b"%PDF-1.7 comprovante"
MESTRE = "segredo-mestre-de-teste"


# ── SEC-B19: conecta no IP validado, sem resolver de novo ────────────────────

async def test_download_conecta_no_ip_validado(monkeypatch):
    respostas = iter([["93.184.216.34"], ["10.0.0.5"]])  # 2ª resolução seria o rebinding
    chamadas = []

    async def resolve(host):
        chamadas.append(host)
        return next(respostas)

    vistos = []

    def handler(req):
        vistos.append(req)
        return httpx.Response(200, content=PDF)

    monkeypatch.setattr(wa, "_resolve_host", resolve)
    monkeypatch.setattr(wa, "_MEDIA_TRANSPORT", httpx.MockTransport(handler))
    data, _ = await wa.download_media("https://media.provedor.example/files/abc")
    assert data == PDF
    assert len(chamadas) == 1  # resolve uma vez só por salto
    req = vistos[0]
    assert req.url.host == "93.184.216.34"
    assert req.headers["host"] == "media.provedor.example"
    assert req.extensions.get("sni_hostname") == "media.provedor.example"


async def test_redirect_relativo_continua_no_host_original(monkeypatch):
    async def resolve(host):
        return ["93.184.216.34"]

    vistos = []

    def handler(req):
        vistos.append(req)
        if req.url.path == "/a":
            return httpx.Response(302, headers={"location": "/b"})
        return httpx.Response(200, content=PDF)

    monkeypatch.setattr(wa, "_resolve_host", resolve)
    monkeypatch.setattr(wa, "_MEDIA_TRANSPORT", httpx.MockTransport(handler))
    await wa.download_media("https://media.provedor.example/a")
    assert [r.headers["host"] for r in vistos] == ["media.provedor.example"] * 2
    assert vistos[1].url.path == "/b"


# ── SEC-B17: media_url só https ──────────────────────────────────────────────

@pytest.mark.parametrize("url", ["javascript:alert(1)", "http://exemplo.com/a.pdf", "data:text/html,x"])
async def test_webhook_recusa_media_url_sem_https(client, tenant_a, monkeypatch, url):
    monkeypatch.setattr(settings, "WHATSAPP_WEBHOOK_SECRET", "")
    r = client.post(f"/api/v1/whatsapp/webhooks/{tenant_a.id}", json={
        "sender_phone": "+5511900000000", "body": "x", "message_type": "document", "media_url": url,
    })
    assert r.status_code == 422


def test_envio_recusa_media_url_sem_https():
    from pydantic import ValidationError

    from app.schemas.whatsapp import SendWhatsAppRequest

    with pytest.raises(ValidationError):
        SendWhatsAppRequest(body="oi", media_url="javascript:alert(1)")
    assert SendWhatsAppRequest(body="oi", media_url="https://exemplo.com/a.pdf").media_url


# ── SEG-04: segredo por escritório ───────────────────────────────────────────

def _segredo(tenant_id) -> str:
    return hmac.new(MESTRE.encode(), f"whatsapp-webhook:v1:{tenant_id}".encode(), hashlib.sha256).hexdigest()


WA = {"sender_phone": "+5511977776666", "body": "oi", "message_type": "text"}


async def test_segredo_de_um_escritorio_nao_vale_para_outro(client, tenant_a, tenant_b, monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_WEBHOOK_SECRET", MESTRE)
    url_a = f"/api/v1/whatsapp/webhooks/{tenant_a.id}"
    assert client.post(url_a, json=WA, headers={"X-Webhook-Secret": _segredo(tenant_b.id)}).status_code == 401
    assert client.post(url_a, json=WA, headers={"X-Webhook-Secret": MESTRE}).status_code == 401
    assert client.post(url_a, json=WA, headers={"X-Webhook-Secret": _segredo(tenant_a.id)}).status_code == 200


async def test_webhook_nao_loga_telefone(client, tenant_a, monkeypatch, caplog):
    monkeypatch.setattr(settings, "WHATSAPP_WEBHOOK_SECRET", MESTRE)
    with caplog.at_level(logging.DEBUG):
        r = client.post(f"/api/v1/whatsapp/webhooks/{tenant_a.id}", json=WA,
                        headers={"X-Webhook-Secret": _segredo(tenant_a.id)})
    assert r.status_code == 200
    # Só os logs da aplicação (o log de SQL do driver em DEBUG não vai para produção).
    textos = [r.getMessage() for r in caplog.records if r.name.startswith("app.")]
    assert textos and not any("977776666" in t for t in textos)


async def test_dono_ve_o_segredo_do_proprio_escritorio(client_with_auth_a, monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_WEBHOOK_SECRET", MESTRE)
    c, user_a, _, _ = client_with_auth_a
    r = c.get("/api/v1/whatsapp/webhook-secret")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["secret"] == _segredo(user_a.tenant_id)
    assert body["path"] == f"/api/v1/whatsapp/webhooks/{user_a.tenant_id}"


async def test_membro_nao_ve_o_segredo(client_with_auth_b, monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_WEBHOOK_SECRET", MESTRE)
    c, _, _, _ = client_with_auth_b  # user_b é MEMBER
    assert c.get("/api/v1/whatsapp/webhook-secret").status_code == 403


async def test_sem_mestre_configurado_nao_inventa_segredo(client_with_auth_a, monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_WEBHOOK_SECRET", "")
    c, _, _, _ = client_with_auth_a
    assert c.get("/api/v1/whatsapp/webhook-secret").status_code == 503


def test_derivacao_estavel_e_por_escritorio(monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_WEBHOOK_SECRET", MESTRE)
    t1, t2 = uuid.uuid4(), uuid.uuid4()
    assert wa.webhook_secret_for_tenant(t1) == _segredo(t1)
    assert wa.webhook_secret_for_tenant(t1) != wa.webhook_secret_for_tenant(t2)
