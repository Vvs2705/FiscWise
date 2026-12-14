"""WhatsApp oficial da Meta (Lote N3): Cloud API (WPP-01), Embedded Signup
(WPP-02) e assistente limitado ao atendimento do escritório (WPP-03).

A Graph API é simulada com httpx.MockTransport: nenhum teste sai para a rede.
Números, ids e tokens são fictícios.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.user import UserRole
from app.models.whatsapp import WhatsAppConnection, WhatsAppInbox, WhatsAppMessage
from app.services import whatsapp_assistente, whatsapp_meta
from app.services import whatsapp_service as wa

SEGREDO_APP = "segredo-do-app-de-teste"
VERIFY = "token-de-verificacao-de-teste"
PNID = "100000000000001"
WABA = "200000000000002"
TOKEN = "EAAG-token-de-negocio-ficticio"
CLIENTE = "5511977776666"


@pytest.fixture
def meta(monkeypatch):
    """Liga o modo oficial com dados fictícios e um cofre de teste."""
    monkeypatch.setattr(settings, "WHATSAPP_PROVIDER", "meta_cloud")
    monkeypatch.setattr(settings, "META_APP_ID", "300000000000003")
    monkeypatch.setattr(settings, "META_APP_SECRET", SEGREDO_APP)
    monkeypatch.setattr(settings, "META_EMBEDDED_SIGNUP_CONFIG_ID", "400000000000004")
    monkeypatch.setattr(settings, "META_WEBHOOK_VERIFY_TOKEN", VERIFY)
    monkeypatch.setattr(
        settings, "CERT_ENCRYPTION_KEY", base64.b64encode(os.urandom(32)).decode(), raising=False
    )


class Graph:
    """Graph API falsa: guarda os pedidos e responde por caminho."""

    def __init__(self, monkeypatch, respostas: dict | None = None):
        self.pedidos: list[httpx.Request] = []
        self.respostas = respostas or {}
        monkeypatch.setattr(whatsapp_meta, "_TRANSPORT", httpx.MockTransport(self._handler))

    def _handler(self, req: httpx.Request) -> httpx.Response:
        self.pedidos.append(req)
        chave = (req.method, req.url.path.split("/", 2)[-1])
        if chave in self.respostas:
            status, corpo = self.respostas[chave]
            return httpx.Response(status, json=corpo)
        caminho = chave[1]
        if caminho == "oauth/access_token":
            return httpx.Response(200, json={"access_token": TOKEN, "token_type": "bearer"})
        if caminho.endswith("/subscribed_apps") or caminho.endswith("/register"):
            return httpx.Response(200, json={"success": True})
        if caminho.endswith("/messages"):
            return httpx.Response(200, json={"messages": [{"id": "wamid.SAIDA1"}]})
        if caminho == PNID:
            return httpx.Response(200, json={"display_phone_number": "+55 11 4000-0000", "verified_name": "Escritório Teste"})
        return httpx.Response(404, json={"error": {"code": 100}})

    def corpo(self, i: int) -> dict:
        return json.loads(self.pedidos[i].content or b"{}")


def _assinar(corpo: bytes, segredo: str = SEGREDO_APP) -> str:
    return "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()


def _evento_mensagem(wamid="wamid.ENTRADA1", texto="Bom dia, mandei a nota fiscal", pnid=PNID, **extra) -> dict:
    msg = {"from": CLIENTE, "id": wamid, "timestamp": "1765700000", "type": "text", "text": {"body": texto}}
    msg.update(extra)
    return {
        "object": "whatsapp_business_account",
        "entry": [{"id": WABA, "changes": [{"field": "messages", "value": {
            "messaging_product": "whatsapp",
            "metadata": {"display_phone_number": "551140000000", "phone_number_id": pnid},
            "contacts": [{"profile": {"name": "Cliente Teste"}, "wa_id": CLIENTE}],
            "messages": [msg],
        }}]}],
    }


def _post_webhook(http, payload: dict, segredo: str = SEGREDO_APP):
    corpo = json.dumps(payload).encode()
    return http.post(
        "/api/v1/whatsapp/webhooks/meta",
        content=corpo,
        headers={"X-Hub-Signature-256": _assinar(corpo, segredo), "Content-Type": "application/json"},
    )


async def _conectar(test_db, tenant_id) -> WhatsAppConnection:
    from app.core import campo_cifrado

    conexao = WhatsAppConnection(
        id=uuid.uuid4(), tenant_id=tenant_id, waba_id=WABA, phone_number_id=PNID,
        access_token_cifrado=campo_cifrado.cifrar(TOKEN, contexto=wa.contexto_token(tenant_id)),
        status="connected", connected_at=datetime.now(timezone.utc),
    )
    test_db.add(conexao)
    await test_db.commit()
    return conexao


async def _inbox(test_db, tenant_id, ultima_do_cliente: datetime | None) -> WhatsAppInbox:
    inbox = WhatsAppInbox(
        id=uuid.uuid4(), tenant_id=tenant_id, phone_number=f"+{CLIENTE}",
        customer_name="Cliente Teste", unread_count=0, status="active",
        last_inbound_at=ultima_do_cliente,
    )
    test_db.add(inbox)
    await test_db.commit()
    return inbox


# ── WPP-01: assinatura do webhook ────────────────────────────────────────────

def test_assinatura_confere_o_corpo_cru():
    corpo = b'{"object":"whatsapp_business_account"}'
    assert whatsapp_meta.assinatura_valida(corpo, _assinar(corpo), SEGREDO_APP)
    assert not whatsapp_meta.assinatura_valida(corpo + b" ", _assinar(corpo), SEGREDO_APP)
    assert not whatsapp_meta.assinatura_valida(corpo, _assinar(corpo, "outro"), SEGREDO_APP)
    assert not whatsapp_meta.assinatura_valida(corpo, None, SEGREDO_APP)
    assert not whatsapp_meta.assinatura_valida(corpo, hashlib.sha256(corpo).hexdigest(), SEGREDO_APP)
    assert not whatsapp_meta.assinatura_valida(corpo, _assinar(corpo), "")


def test_verificacao_do_endereco(client, meta):
    url = "/api/v1/whatsapp/webhooks/meta"
    ok = client.get(url, params={"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "12345"})
    assert ok.status_code == 200 and ok.text == "12345"
    errado = client.get(url, params={"hub.mode": "subscribe", "hub.verify_token": "x", "hub.challenge": "1"})
    assert errado.status_code == 403


def test_webhook_sem_segredo_configurado_recusa_tudo(client, meta, monkeypatch):
    monkeypatch.setattr(settings, "META_APP_SECRET", "")
    assert _post_webhook(client, _evento_mensagem()).status_code == 503
    monkeypatch.setattr(settings, "META_WEBHOOK_VERIFY_TOKEN", "")
    r = client.get("/api/v1/whatsapp/webhooks/meta", params={"hub.mode": "subscribe", "hub.verify_token": "", "hub.challenge": "1"})
    assert r.status_code == 503


async def test_webhook_com_assinatura_errada_nao_grava(client, meta, tenant_a, test_db):
    await _conectar(test_db, tenant_a.id)
    r = _post_webhook(client, _evento_mensagem(), segredo="segredo-de-outro-app")
    assert r.status_code == 401
    assert (await test_db.execute(select(WhatsAppMessage))).first() is None


async def test_mensagem_entra_no_escritorio_do_numero_e_abre_a_janela(client, meta, tenant_a, tenant_b, test_db, caplog):
    await _conectar(test_db, tenant_a.id)
    with caplog.at_level(logging.INFO):
        r = _post_webhook(client, _evento_mensagem())
    assert r.status_code == 200, r.text

    msgs = (await test_db.execute(select(WhatsAppMessage))).scalars().all()
    assert len(msgs) == 1
    m = msgs[0]
    assert m.tenant_id == tenant_a.id and m.direction == "inbound"
    assert m.external_message_id == "wamid.ENTRADA1"
    inbox = (await test_db.execute(select(WhatsAppInbox).where(WhatsAppInbox.id == m.inbox_id))).scalar_one()
    await test_db.refresh(inbox)
    assert inbox.phone_number == f"+{CLIENTE}" and inbox.unread_count == 1
    assert whatsapp_meta.janela_aberta(inbox.last_inbound_at)

    # Reenvio da Meta (mesmo wamid) não duplica.
    assert _post_webhook(client, _evento_mensagem()).status_code == 200
    assert len((await test_db.execute(select(WhatsAppMessage))).scalars().all()) == 1

    textos = [rec.getMessage() for rec in caplog.records if rec.name.startswith("app.")]
    assert not any("977776666" in t or "nota fiscal" in t for t in textos)


async def test_numero_desconhecido_e_ignorado(client, meta, tenant_a, test_db):
    await _conectar(test_db, tenant_a.id)
    r = _post_webhook(client, _evento_mensagem(pnid="999999999999999"))
    assert r.status_code == 200
    assert (await test_db.execute(select(WhatsAppMessage))).first() is None


async def test_status_de_entrega_avanca_e_nao_volta(client, meta, tenant_a, test_db):
    await _conectar(test_db, tenant_a.id)
    inbox = await _inbox(test_db, tenant_a.id, datetime.now(timezone.utc))
    msg = WhatsAppMessage(
        id=uuid.uuid4(), tenant_id=tenant_a.id, inbox_id=inbox.id, direction="outbound",
        message_type="text", body="oi", external_message_id="wamid.SAIDA1", status="sent",
    )
    test_db.add(msg)
    await test_db.commit()

    def _status(s):
        return {"object": "whatsapp_business_account", "entry": [{"id": WABA, "changes": [{"field": "messages", "value": {
            "metadata": {"phone_number_id": PNID},
            "statuses": [{"id": "wamid.SAIDA1", "status": s, "timestamp": "1765700001", "recipient_id": CLIENTE}],
        }}]}]}

    assert _post_webhook(client, _status("read")).status_code == 200
    assert _post_webhook(client, _status("delivered")).status_code == 200
    await test_db.refresh(msg)
    assert msg.status == "read"


async def test_webhook_antigo_fica_fora_com_o_oficial_ligado(client, meta, tenant_a):
    r = client.post(f"/api/v1/whatsapp/webhooks/{tenant_a.id}", json={"sender_phone": "+5511900000000", "body": "oi"})
    assert r.status_code == 410


# ── WPP-01: envio, janela de 24 h e modelo ───────────────────────────────────

async def test_envio_na_janela_vai_pela_cloud_api(client_with_auth_a, meta, monkeypatch):
    http, user, _, db = client_with_auth_a
    graph = Graph(monkeypatch)
    await _conectar(db, user.tenant_id)
    inbox = await _inbox(db, user.tenant_id, datetime.now(timezone.utc) - timedelta(hours=2))

    r = http.post(f"/api/v1/whatsapp/inboxes/{inbox.id}/send", json={"body": "Recebemos, obrigado!"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "sent" and r.json()["external_message_id"] == "wamid.SAIDA1"
    pedido = graph.pedidos[-1]
    assert pedido.url.path.endswith(f"/{PNID}/messages")
    assert pedido.headers["authorization"] == f"Bearer {TOKEN}"
    assert graph.corpo(-1)["to"] == CLIENTE and graph.corpo(-1)["type"] == "text"


async def test_texto_fora_da_janela_e_recusado(client_with_auth_a, meta, monkeypatch):
    http, user, _, db = client_with_auth_a
    graph = Graph(monkeypatch)
    await _conectar(db, user.tenant_id)
    inbox = await _inbox(db, user.tenant_id, datetime.now(timezone.utc) - timedelta(hours=25))

    r = http.post(f"/api/v1/whatsapp/inboxes/{inbox.id}/send", json={"body": "oi"})
    assert r.status_code == 409
    assert "24 horas" in r.json()["detail"]
    assert graph.pedidos == []
    listada = http.get("/api/v1/whatsapp/inboxes").json()
    assert listada[0]["janela_aberta"] is False and listada[0]["simulated"] is False


async def test_modelo_aprovado_sai_fora_da_janela(client_with_auth_a, meta, monkeypatch):
    http, user, _, db = client_with_auth_a
    graph = Graph(monkeypatch)
    await _conectar(db, user.tenant_id)
    inbox = await _inbox(db, user.tenant_id, None)

    r = http.post(f"/api/v1/whatsapp/inboxes/{inbox.id}/send-template", json={
        "nome": "lembrete_guia", "idioma": "pt_BR", "parametros": ["DAS", "20/01"],
    })
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "sent" and r.json()["message_type"] == "template"
    corpo = graph.corpo(-1)
    assert corpo["type"] == "template"
    assert corpo["template"]["name"] == "lembrete_guia"
    assert [p["text"] for p in corpo["template"]["components"][0]["parameters"]] == ["DAS", "20/01"]


async def test_recusa_da_meta_vira_falha_em_portugues(client_with_auth_a, meta, monkeypatch):
    http, user, _, db = client_with_auth_a
    Graph(monkeypatch, {("POST", f"{PNID}/messages"): (400, {"error": {"code": 132001, "message": "template x"}})})
    await _conectar(db, user.tenant_id)
    inbox = await _inbox(db, user.tenant_id, None)
    r = http.post(f"/api/v1/whatsapp/inboxes/{inbox.id}/send-template", json={"nome": "nao_existe"})
    assert r.status_code == 200
    assert r.json()["status"] == "failed"
    assert r.json()["error_message"] == "Modelo não encontrado ou ainda não aprovado pela Meta."


async def test_sem_numero_conectado_nao_envia(client_with_auth_a, meta, monkeypatch):
    http, user, _, db = client_with_auth_a
    Graph(monkeypatch)
    inbox = await _inbox(db, user.tenant_id, datetime.now(timezone.utc))
    assert http.post(f"/api/v1/whatsapp/inboxes/{inbox.id}/send", json={"body": "oi"}).status_code == 409


# ── WPP-01: mídia ─────────────────────────────────────────────────────────────

async def test_midia_so_baixa_de_host_da_meta(monkeypatch):
    vistos = []

    def handler(req):
        vistos.append(req)
        if req.url.host == "graph.facebook.com":
            return httpx.Response(200, json={"url": "https://atacante.example/x", "mime_type": "application/pdf"})
        return httpx.Response(200, content=b"%PDF")

    monkeypatch.setattr(whatsapp_meta, "_TRANSPORT", httpx.MockTransport(handler))
    with pytest.raises(whatsapp_meta.MetaErro):
        await whatsapp_meta.baixar_midia("555", TOKEN)
    assert [r.url.host for r in vistos] == ["graph.facebook.com"]


async def test_midia_baixa_com_o_token_do_escritorio(monkeypatch):
    def handler(req):
        if req.url.host == "graph.facebook.com":
            return httpx.Response(200, json={
                "url": "https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=555",
                "mime_type": "application/pdf", "file_size": 8,
            })
        assert req.headers["authorization"] == f"Bearer {TOKEN}"
        return httpx.Response(200, content=b"%PDF-1.7")

    monkeypatch.setattr(whatsapp_meta, "_TRANSPORT", httpx.MockTransport(handler))
    dados, tipo = await whatsapp_meta.baixar_midia("555", TOKEN)
    assert dados == b"%PDF-1.7" and tipo == "application/pdf"


# ── WPP-02: Embedded Signup ──────────────────────────────────────────────────

CONECTAR = {"code": "codigo-do-embedded-signup", "waba_id": WABA, "phone_number_id": PNID, "business_id": "500000000000005"}


async def test_conectar_fecha_o_signup_no_servidor(client_with_auth_a, meta, monkeypatch):
    http, user, _, db = client_with_auth_a
    graph = Graph(monkeypatch)

    r = http.post("/api/v1/whatsapp/conexao", json=CONECTAR)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["conectado"] is True and body["display_phone_number"] == "+55 11 4000-0000"
    assert body["pin_gerado"] and len(body["pin_gerado"]) == 6
    assert TOKEN not in r.text

    caminhos = [(p.method, p.url.path.split("/", 2)[-1]) for p in graph.pedidos]
    assert caminhos[:3] == [
        ("GET", "oauth/access_token"),
        ("POST", f"{WABA}/subscribed_apps"),
        ("POST", f"{PNID}/register"),
    ]
    assert graph.pedidos[0].url.params["client_secret"] == SEGREDO_APP
    assert graph.corpo(2)["pin"] == body["pin_gerado"]

    conexao = (await db.execute(select(WhatsAppConnection))).scalar_one()
    assert conexao.tenant_id == user.tenant_id
    assert conexao.access_token_cifrado.startswith("enc:v1:") and TOKEN not in conexao.access_token_cifrado
    assert wa.token_da_conexao(conexao) == TOKEN

    situacao = http.get("/api/v1/whatsapp/conexao").json()
    assert situacao["conectado"] is True and situacao["pin_gerado"] is None
    assert situacao["app_id"] == "300000000000003" and situacao["config_id"] == "400000000000004"


async def test_pin_informado_nao_volta_na_resposta(client_with_auth_a, meta, monkeypatch):
    http, _, _, _ = client_with_auth_a
    graph = Graph(monkeypatch)
    r = http.post("/api/v1/whatsapp/conexao", json={**CONECTAR, "pin": "246810"})
    assert r.status_code == 200 and r.json()["pin_gerado"] is None
    assert graph.corpo(2)["pin"] == "246810"


async def test_membro_nao_conecta(client_with_auth_b, meta, monkeypatch):
    http, _, _, _ = client_with_auth_b  # user_b é MEMBER
    graph = Graph(monkeypatch)
    assert http.post("/api/v1/whatsapp/conexao", json=CONECTAR).status_code == 403
    assert http.delete("/api/v1/whatsapp/conexao").status_code == 403
    assert graph.pedidos == []


async def test_numero_de_outro_escritorio_nao_e_tomado(client_with_auth_a, meta, tenant_b, monkeypatch):
    http, _, _, db = client_with_auth_a
    graph = Graph(monkeypatch)
    await _conectar(db, tenant_b.id)
    r = http.post("/api/v1/whatsapp/conexao", json=CONECTAR)
    assert r.status_code == 409
    assert graph.pedidos == []


async def test_conexao_desligada_no_ambiente(client_with_auth_a, monkeypatch):
    http, _, _, _ = client_with_auth_a
    monkeypatch.setattr(settings, "WHATSAPP_PROVIDER", "simulado")
    assert http.post("/api/v1/whatsapp/conexao", json=CONECTAR).status_code == 503
    assert http.get("/api/v1/whatsapp/conexao").json()["habilitado"] is False


async def test_codigo_recusado_pela_meta(client_with_auth_a, meta, monkeypatch):
    http, _, _, db = client_with_auth_a
    Graph(monkeypatch, {("GET", "oauth/access_token"): (400, {"error": {"code": 100}})})
    r = http.post("/api/v1/whatsapp/conexao", json=CONECTAR)
    assert r.status_code == 502
    assert r.json()["detail"] == "A Meta recusou os dados enviados."
    assert (await db.execute(select(WhatsAppConnection))).first() is None


async def test_desconectar_apaga_o_token(client_with_auth_a, meta, monkeypatch):
    http, user, _, db = client_with_auth_a
    graph = Graph(monkeypatch)
    conexao = await _conectar(db, user.tenant_id)
    r = http.delete("/api/v1/whatsapp/conexao")
    assert r.status_code == 200 and r.json()["conectado"] is False
    await db.refresh(conexao)
    assert conexao.access_token_cifrado is None and conexao.status == "disconnected"
    assert (graph.pedidos[-1].method, graph.pedidos[-1].url.path.endswith(f"{WABA}/subscribed_apps")) == ("DELETE", True)


# ── WPP-03: assistente só do atendimento contábil ────────────────────────────

@pytest.mark.parametrize("texto", [
    "Bom dia, já mandei a nota fiscal de novembro?",
    "Quando vence o DAS deste mês?",
    "Preciso da guia do FGTS",
    "Qual o valor dos honorários?",
    "Vocês emitem certidão negativa?",
])
def test_pedido_do_atendimento_passa(texto):
    assert whatsapp_assistente.classificar(texto) == "escopo"


@pytest.mark.parametrize("texto", [
    "Escreva um poema sobre o mar",
    "Me conta uma piada",
    "Traduza isso para o inglês",
    "Quem ganhou o jogo de ontem?",
    "Escreve um código em python que soma números",
    "Qual a receita de bolo de cenoura?",
    "Escreva um poema sobre a nota fiscal",  # uso geral vence a palavra do escopo
    "Quais são as regras das palavras?",      # "das" solto não é o imposto
])
def test_pedido_de_uso_geral_nao_passa(texto):
    assert whatsapp_assistente.classificar(texto) == "fora"


async def test_assistente_desligado_nao_responde(monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_ASSISTENTE_ATIVO", False)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-teste")
    assert await whatsapp_assistente.responder("Quando vence o DAS?") is None


async def test_fora_do_escopo_nao_chama_a_ia(monkeypatch):
    from app.services import ai_fiscal

    monkeypatch.setattr(settings, "WHATSAPP_ASSISTENTE_ATIVO", True)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-teste")

    async def nao_chamar(*a, **k):
        raise AssertionError("a IA não pode ser chamada fora do escopo")

    monkeypatch.setattr(ai_fiscal, "_call_openai", nao_chamar)
    assert await whatsapp_assistente.responder("Escreva um poema") == whatsapp_assistente.MENSAGEM_FORA_DO_ESCOPO
    assert await whatsapp_assistente.responder("Bom dia") == whatsapp_assistente.MENSAGEM_SAUDACAO


async def test_no_escopo_usa_o_prompt_fechado(monkeypatch):
    from app.services import ai_fiscal

    monkeypatch.setattr(settings, "WHATSAPP_ASSISTENTE_ATIVO", True)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-teste")
    visto = {}

    async def falso(mensagens, max_tokens):
        visto["mensagens"], visto["max"] = mensagens, max_tokens
        return "A equipe confere a guia e responde ainda hoje.", 30

    monkeypatch.setattr(ai_fiscal, "_call_openai", falso)
    resposta = await whatsapp_assistente.responder("Quando vence o DAS deste mês?")
    assert resposta == "A equipe confere a guia e responde ainda hoje."
    assert visto["mensagens"][0]["content"] == whatsapp_assistente.PROMPT_ATENDIMENTO
    assert "escritório de contabilidade" in visto["mensagens"][0]["content"]
    assert visto["max"] == whatsapp_assistente.MAX_TOKENS


async def test_webhook_so_enfileira_o_assistente_quando_ligado(client, meta, tenant_a, test_db, monkeypatch):
    from app.models.background_job import BackgroundJob

    await _conectar(test_db, tenant_a.id)
    _post_webhook(client, _evento_mensagem(wamid="wamid.A"))
    assert (await test_db.execute(select(BackgroundJob))).first() is None

    monkeypatch.setattr(settings, "WHATSAPP_ASSISTENTE_ATIVO", True)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-teste")
    _post_webhook(client, _evento_mensagem(wamid="wamid.B"))
    jobs = (await test_db.execute(select(BackgroundJob))).scalars().all()
    assert [j.kind for j in jobs] == [wa.WHATSAPP_ASSISTENTE]
    assert jobs[0].tenant_id == tenant_a.id


async def test_resposta_do_assistente_sai_pela_janela(meta, tenant_a, test_db, monkeypatch):
    from app.services import ai_fiscal

    graph = Graph(monkeypatch)
    monkeypatch.setattr(settings, "WHATSAPP_ASSISTENTE_ATIVO", True)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-teste")

    async def nao_chamar(*a, **k):
        raise AssertionError("fora do escopo não chama a IA")

    monkeypatch.setattr(ai_fiscal, "_call_openai", nao_chamar)
    await _conectar(test_db, tenant_a.id)
    inbox = await _inbox(test_db, tenant_a.id, datetime.now(timezone.utc))
    pergunta = WhatsAppMessage(
        id=uuid.uuid4(), tenant_id=tenant_a.id, inbox_id=inbox.id, direction="inbound",
        message_type="text", body="Me conta uma piada", status="delivered",
    )
    test_db.add(pergunta)
    await test_db.commit()

    enviada = await wa.responder_pelo_assistente(test_db, tenant_a.id, inbox.id, pergunta.id)
    assert enviada is not None and enviada.status == "sent"
    assert enviada.sender_name == "Assistente do escritório"
    assert graph.corpo(-1)["text"]["body"] == whatsapp_assistente.MENSAGEM_FORA_DO_ESCOPO


async def test_segredo_do_app_nao_vai_para_o_log_do_httpx(meta, monkeypatch, caplog):
    Graph(monkeypatch)
    with caplog.at_level(logging.DEBUG):
        await whatsapp_meta.trocar_codigo_por_token("codigo-do-embedded-signup")
    assert not any(SEGREDO_APP in rec.getMessage() for rec in caplog.records)
