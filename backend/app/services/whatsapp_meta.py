"""Cliente da Cloud API oficial do WhatsApp (Meta) — Lote N3, WPP-01 e WPP-02.

Rota escolhida (D-16): a V-STACK vira Tech Provider na Meta, sem provedor
pago no meio. Cada escritório conecta o PRÓPRIO número pelo Embedded Signup e
cadastra o próprio cartão no WhatsApp Manager; o FiscWise guarda só o token de
negócio daquele escritório (cifrado) e fala com a Graph API em nome dele.

O que este módulo faz:
- conferir a assinatura do webhook (X-Hub-Signature-256 = HMAC-SHA256 do corpo
  CRU com o segredo do app);
- trocar o código do Embedded Signup pelo token de negócio, inscrever o app
  nos webhooks da conta (WABA) e registrar o número;
- enviar texto (só dentro da janela de 24 h) e modelo aprovado (fora dela);
- ler os eventos do webhook (mensagens e status de entrega);
- baixar mídia recebida (id da mídia -> URL temporária da Meta -> bytes).

Tudo é servidor a servidor. Endereço fixo (graph.facebook.com), então não há
URL vinda de usuário aqui; a mídia só é baixada de hosts da própria Meta.
Nada de token, telefone ou corpo de mensagem nos logs.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx

logger = logging.getLogger(__name__)

GRAPH_HOST = "https://graph.facebook.com"
TIMEOUT_S = 15.0
MEDIA_MAX_BYTES = 20 * 1024 * 1024
JANELA_ATENDIMENTO = timedelta(hours=24)
# Hosts de onde a Meta entrega mídia (URL temporária devolvida por GET /{media_id}).
HOSTS_DE_MIDIA = (".fbsbx.com", ".facebook.com", ".whatsapp.net", ".fbcdn.net")

_TRANSPORT: Optional[httpx.AsyncBaseTransport] = None  # testes injetam MockTransport


class _SemUrlDaMeta(logging.Filter):
    """O httpx loga cada pedido em INFO com a URL inteira. Na troca do código a
    URL leva o segredo do app (client_secret) e a URL de mídia leva uma
    assinatura temporária: esses registros não vão para o log."""

    def filter(self, record: logging.LogRecord) -> bool:
        texto = " ".join(str(a) for a in (record.args or ()) if a is not None) if isinstance(record.args, tuple) else ""
        return not any(h in texto for h in ("graph.facebook.com", "fbsbx.com", "whatsapp.net", "fbcdn.net"))


_FILTRO_LOG = _SemUrlDaMeta()
if _FILTRO_LOG not in logging.getLogger("httpx").filters:
    logging.getLogger("httpx").addFilter(_FILTRO_LOG)


class MetaIndisponivel(RuntimeError):
    """Integração não configurada neste ambiente (faltam dados do app)."""


class MetaErro(RuntimeError):
    """A Graph API recusou ou falhou. `mensagem` é curta, em português e segura
    para mostrar ao usuário; `codigo` é o código de erro da Meta (sem PII)."""

    def __init__(self, mensagem: str, codigo: Optional[int] = None) -> None:
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.codigo = codigo


# ── configuração ────────────────────────────────────────────────────────────

def provider_ativo() -> bool:
    from app.core.config import settings

    return (settings.WHATSAPP_PROVIDER or "").strip().lower() == "meta_cloud"


def _versao() -> str:
    from app.core.config import settings

    v = (settings.WHATSAPP_GRAPH_API_VERSION or "v27.0").strip()
    return v if v.startswith("v") else f"v{v}"


def _url(caminho: str) -> str:
    return f"{GRAPH_HOST}/{_versao()}/{caminho.lstrip('/')}"


def config_publica() -> dict[str, Any]:
    """O que o navegador precisa para abrir o Embedded Signup (nada secreto)."""
    from app.core.config import settings

    pronto = bool(
        provider_ativo()
        and settings.META_APP_ID
        and settings.META_APP_SECRET
        and settings.META_EMBEDDED_SIGNUP_CONFIG_ID
    )
    return {
        "habilitado": pronto,
        "app_id": settings.META_APP_ID or None,
        "config_id": settings.META_EMBEDDED_SIGNUP_CONFIG_ID or None,
        "graph_api_version": _versao(),
    }


# ── webhook ─────────────────────────────────────────────────────────────────

def assinatura_valida(corpo: bytes, cabecalho: Optional[str], segredo_app: str) -> bool:
    """Confere X-Hub-Signature-256 ("sha256=<hex>") contra o corpo CRU."""
    if not segredo_app or not cabecalho or not cabecalho.startswith("sha256="):
        return False
    esperado = hmac.new(segredo_app.encode(), corpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(cabecalho[len("sha256="):].strip().lower(), esperado)


@dataclass
class MensagemRecebida:
    phone_number_id: str
    de: str  # wa_id do cliente (só dígitos)
    nome: Optional[str]
    id_externo: str
    tipo: str  # text | image | document | audio | outro
    texto: Optional[str]
    media_id: Optional[str] = None
    nome_arquivo: Optional[str] = None
    enviada_em: Optional[datetime] = None


@dataclass
class StatusEntrega:
    phone_number_id: str
    id_externo: str
    status: str  # sent | delivered | read | failed
    erro: Optional[str] = None


@dataclass
class EventosWebhook:
    mensagens: list[MensagemRecebida] = field(default_factory=list)
    status: list[StatusEntrega] = field(default_factory=list)


_TIPOS_SUPORTADOS = {"text", "image", "document", "audio"}


def ler_eventos(payload: dict[str, Any]) -> EventosWebhook:
    """Extrai mensagens e status de um POST do webhook (objeto whatsapp_business_account).
    Entradas fora do formato esperado são ignoradas, nunca derrubam o webhook."""
    eventos = EventosWebhook()
    if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
        return eventos
    for entry in payload.get("entry") or []:
        for change in (entry or {}).get("changes") or []:
            if (change or {}).get("field") != "messages":
                continue
            valor = change.get("value") or {}
            pnid = str((valor.get("metadata") or {}).get("phone_number_id") or "")
            if not pnid:
                continue
            nomes = {
                str(c.get("wa_id")): ((c.get("profile") or {}).get("name"))
                for c in valor.get("contacts") or []
                if isinstance(c, dict)
            }
            for m in valor.get("messages") or []:
                if not isinstance(m, dict) or not m.get("id") or not m.get("from"):
                    continue
                tipo = m.get("type") or "outro"
                texto = None
                media_id = None
                nome_arquivo = None
                if tipo == "text":
                    texto = (m.get("text") or {}).get("body")
                elif tipo in ("image", "document", "audio"):
                    media = m.get(tipo) or {}
                    media_id = media.get("id")
                    texto = media.get("caption")
                    nome_arquivo = media.get("filename")
                if tipo not in _TIPOS_SUPORTADOS:
                    texto = "[Tipo de mensagem ainda não suportado]"
                    tipo = "text"
                enviada_em = None
                ts = m.get("timestamp")
                if ts and str(ts).isdigit():
                    enviada_em = datetime.fromtimestamp(int(ts), tz=timezone.utc)
                de = "".join(ch for ch in str(m["from"]) if ch.isdigit())
                eventos.mensagens.append(MensagemRecebida(
                    phone_number_id=pnid,
                    de=de,
                    nome=nomes.get(str(m["from"])),
                    id_externo=str(m["id"]),
                    tipo=tipo,
                    texto=texto,
                    media_id=media_id,
                    nome_arquivo=nome_arquivo,
                    enviada_em=enviada_em,
                ))
            for s in valor.get("statuses") or []:
                if not isinstance(s, dict) or not s.get("id") or not s.get("status"):
                    continue
                erro = None
                if s.get("status") == "failed":
                    erros = s.get("errors") or [{}]
                    erro = f"meta_{(erros[0] or {}).get('code', 'erro')}"
                eventos.status.append(StatusEntrega(
                    phone_number_id=pnid, id_externo=str(s["id"]), status=str(s["status"]), erro=erro,
                ))
    return eventos


def janela_aberta(ultima_do_cliente: Optional[datetime], agora: Optional[datetime] = None) -> bool:
    """Janela de atendimento de 24 h: texto livre só até 24 h depois da última
    mensagem DO CLIENTE. Fora dela, só modelo aprovado pela Meta."""
    if ultima_do_cliente is None:
        return False
    if ultima_do_cliente.tzinfo is None:
        ultima_do_cliente = ultima_do_cliente.replace(tzinfo=timezone.utc)
    agora = agora or datetime.now(timezone.utc)
    return agora - ultima_do_cliente < JANELA_ATENDIMENTO


# ── Graph API ───────────────────────────────────────────────────────────────

_ERROS_CONHECIDOS = {
    131047: "Fora da janela de 24 horas: envie um modelo aprovado.",
    131026: "O número do cliente não pode receber mensagens do WhatsApp.",
    132001: "Modelo não encontrado ou ainda não aprovado pela Meta.",
    133010: "O número do escritório ainda não está registrado na Meta.",
    190: "A conexão com a Meta expirou. Conecte o WhatsApp de novo.",
    100: "A Meta recusou os dados enviados.",
}


def _erro_da_resposta(resp: httpx.Response) -> MetaErro:
    codigo = None
    try:
        corpo = resp.json()
        codigo = int((corpo.get("error") or {}).get("code"))
    except (ValueError, TypeError, AttributeError):
        pass
    mensagem = _ERROS_CONHECIDOS.get(codigo or -1, "A Meta recusou o pedido. Tente de novo em instantes.")
    return MetaErro(mensagem, codigo)


async def _pedir(
    metodo: str,
    caminho: str,
    *,
    token: Optional[str] = None,
    params: Optional[dict[str, Any]] = None,
    json: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx.AsyncClient(timeout=TIMEOUT_S, transport=_TRANSPORT) as client:
        try:
            resp = await client.request(metodo, _url(caminho), headers=headers, params=params, json=json)
        except httpx.HTTPError as exc:
            logger.warning("whatsapp_meta_rede_falhou caminho=%s tipo=%s", caminho.split("/")[-1], type(exc).__name__)
            raise MetaErro("Não foi possível falar com a Meta agora. Tente de novo em instantes.")
    if resp.status_code >= 400:
        erro = _erro_da_resposta(resp)
        logger.warning("whatsapp_meta_recusou status=%s codigo=%s", resp.status_code, erro.codigo)
        raise erro
    try:
        return resp.json()
    except ValueError:
        raise MetaErro("Resposta inesperada da Meta.")


async def trocar_codigo_por_token(codigo: str) -> str:
    """Troca o código do Embedded Signup (vale 5 minutos) pelo token de negócio."""
    from app.core.config import settings

    if not (settings.META_APP_ID and settings.META_APP_SECRET):
        raise MetaIndisponivel("Integração com a Meta não configurada.")
    dados = await _pedir("GET", "oauth/access_token", params={
        "client_id": settings.META_APP_ID,
        "client_secret": settings.META_APP_SECRET,
        "code": codigo,
    })
    token = dados.get("access_token")
    if not token:
        raise MetaErro("A Meta não devolveu o acesso. Refaça a conexão.")
    return str(token)


async def inscrever_app_na_waba(waba_id: str, token: str) -> None:
    await _pedir("POST", f"{waba_id}/subscribed_apps", token=token)


async def desinscrever_app_da_waba(waba_id: str, token: str) -> None:
    await _pedir("DELETE", f"{waba_id}/subscribed_apps", token=token)


async def registrar_numero(phone_number_id: str, pin: str, token: str) -> None:
    await _pedir("POST", f"{phone_number_id}/register", token=token, json={
        "messaging_product": "whatsapp", "pin": pin,
    })


async def dados_do_numero(phone_number_id: str, token: str) -> dict[str, Any]:
    return await _pedir("GET", phone_number_id, token=token, params={
        "fields": "display_phone_number,verified_name",
    })


async def enviar_texto(phone_number_id: str, token: str, para: str, texto: str) -> str:
    dados = await _pedir("POST", f"{phone_number_id}/messages", token=token, json={
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": para,
        "type": "text",
        "text": {"preview_url": False, "body": texto},
    })
    return _id_da_mensagem(dados)


async def enviar_modelo(
    phone_number_id: str,
    token: str,
    para: str,
    nome: str,
    idioma: str = "pt_BR",
    parametros: Optional[list[str]] = None,
) -> str:
    template: dict[str, Any] = {"name": nome, "language": {"code": idioma}}
    if parametros:
        template["components"] = [{
            "type": "body",
            "parameters": [{"type": "text", "text": p} for p in parametros],
        }]
    dados = await _pedir("POST", f"{phone_number_id}/messages", token=token, json={
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": para,
        "type": "template",
        "template": template,
    })
    return _id_da_mensagem(dados)


def _id_da_mensagem(dados: dict[str, Any]) -> str:
    try:
        return str(dados["messages"][0]["id"])
    except (KeyError, IndexError, TypeError):
        raise MetaErro("A Meta não confirmou o envio.")


def _host_de_midia_ok(url: str) -> bool:
    try:
        u = httpx.URL(url)
    except Exception:  # noqa: BLE001
        return False
    host = (u.host or "").lower()
    return u.scheme == "https" and any(host.endswith(suf) for suf in HOSTS_DE_MIDIA)


async def baixar_midia(media_id: str, token: str) -> tuple[bytes, str]:
    """GET /{media_id} devolve uma URL temporária (5 min) que também exige o
    token. Só baixa de host da Meta, com teto de 20 MB e sem seguir redirect."""
    info = await _pedir("GET", media_id, token=token)
    url = str(info.get("url") or "")
    if not _host_de_midia_ok(url):
        raise MetaErro("Endereço de mídia inesperado.")
    declarado = info.get("file_size")
    if isinstance(declarado, int) and declarado > MEDIA_MAX_BYTES:
        raise MetaErro("Arquivo maior que 20 MB.")
    async with httpx.AsyncClient(timeout=TIMEOUT_S, transport=_TRANSPORT, follow_redirects=False) as client:
        try:
            async with client.stream("GET", url, headers={"Authorization": f"Bearer {token}"}) as resp:
                if resp.status_code != 200:
                    raise MetaErro("A Meta não entregou o arquivo.")
                partes: list[bytes] = []
                tamanho = 0
                async for parte in resp.aiter_bytes():
                    tamanho += len(parte)
                    if tamanho > MEDIA_MAX_BYTES:
                        raise MetaErro("Arquivo maior que 20 MB.")
                    partes.append(parte)
                return b"".join(partes), str(info.get("mime_type") or resp.headers.get("content-type", ""))
        except httpx.HTTPError as exc:
            logger.warning("whatsapp_meta_midia_falhou tipo=%s", type(exc).__name__)
            raise MetaErro("Não foi possível baixar o arquivo da Meta.")
