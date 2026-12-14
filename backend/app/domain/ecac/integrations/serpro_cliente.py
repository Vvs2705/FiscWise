"""Cliente HTTP do SERPRO Integra Contador (e-CAC e Caixa Postal).

Uma chamada ao Integra Contador é um POST num dos endpoints do gateway
(/Consultar, /Apoiar, /Emitir, /Monitorar...) com o envelope:

    {"contratante": {...}, "autorPedidoDados": {...}, "contribuinte": {...},
     "pedidoDados": {"idSistema", "idServico", "versaoSistema", "dados"}}

Ambientes:
- ``trial``: o ambiente de demonstração público do SERPRO (dados simulados,
  sem custo, sem certificado). O token é o de demonstração que o próprio
  SERPRO publica na documentação; não é segredo. Só é aceito fora de produção.
- ``producao``: OAuth (client_credentials) com Consumer Key/Secret do contrato
  do escritório e TLS mútuo com o e-CNPJ do escritório (certificado A1 do
  cofre). Credenciais de cada escritório ficam cifradas (serpro_credenciais.py).

Nada de robô nem raspagem do e-CAC: só a API oficial do SERPRO.
Nunca logar chave, segredo, token nem o conteúdo das respostas.
"""

from __future__ import annotations

import json
import logging
import ssl
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import httpx

from app.core.http_client import ExternalServiceError, external_client, request_with_retry

logger = logging.getLogger(__name__)

AMBIENTE_TRIAL = "trial"
AMBIENTE_PRODUCAO = "producao"

TRIAL_BASE_URL = "https://gateway.apiserpro.serpro.gov.br/integra-contador-trial/v1"
# Token de demonstração publicado pelo SERPRO para o ambiente trial (público).
TRIAL_TOKEN_PUBLICO = "06aef429-a981-3ec5-a1f8-71d38d86481e"  # gitleaks:allow
# No trial o SERPRO aceita qualquer CNPJ de contratante/autor.
TRIAL_CNPJ_CONTRATANTE = "00000000000000"

PRODUCAO_BASE_URL = "https://gateway.apiserpro.serpro.gov.br/integra-contador/v1"
PRODUCAO_AUTH_URL = "https://autenticacao.sapi.serpro.gov.br/authenticate"


class ErroSerpro(RuntimeError):
    """Falha numa chamada ao Integra Contador (mensagem em português, sem dado pessoal)."""

    def __init__(self, mensagem: str, *, transitorio: bool = False, status_http: Optional[int] = None):
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.transitorio = transitorio
        self.status_http = status_http


class AutorizacaoAusente(ErroSerpro):
    """O contribuinte não autorizou o escritório (procuração eletrônica no e-CAC)."""


class CredenciaisRecusadas(ErroSerpro):
    """Consumer Key/Secret ou certificado recusados pelo SERPRO."""


MSG_AUTORIZACAO_AUSENTE = (
    "O cliente ainda não autorizou o escritório no e-CAC. Peça a procuração eletrônica "
    "para o escritório (com os serviços do Integra Contador) e consulte de novo."
)
MSG_CREDENCIAIS_RECUSADAS = (
    "O SERPRO recusou as credenciais do escritório. Confira a Consumer Key, o Consumer "
    "Secret e o certificado em Configurações."
)
MSG_INDISPONIVEL = "O SERPRO não respondeu agora. Tente de novo em alguns minutos."


@dataclass(frozen=True)
class SerproConfig:
    ambiente: str
    base_url: str
    contratante_cnpj: str
    autor_pedido_cnpj: str
    auth_url: str = PRODUCAO_AUTH_URL
    consumer_key: str = field(default="", repr=False)
    consumer_secret: str = field(default="", repr=False)
    # TLS mútuo: SSLContext com o e-CNPJ do cofre, ou caminho(s) PEM legados.
    ssl_context: Optional[ssl.SSLContext] = field(default=None, repr=False)
    cert: Optional[Any] = field(default=None, repr=False)
    timeout: float = 30.0

    @property
    def simulado(self) -> bool:
        return self.ambiente == AMBIENTE_TRIAL


def config_trial(timeout: float = 30.0) -> SerproConfig:
    return SerproConfig(
        ambiente=AMBIENTE_TRIAL,
        base_url=TRIAL_BASE_URL,
        contratante_cnpj=TRIAL_CNPJ_CONTRATANTE,
        autor_pedido_cnpj=TRIAL_CNPJ_CONTRATANTE,
        timeout=timeout,
    )


def somente_digitos(valor: Any) -> str:
    return "".join(ch for ch in str(valor or "") if ch.isdigit())


def tipo_documento(numero: str) -> int:
    """1 = CPF, 2 = CNPJ (convenção do Integra Contador)."""
    return 1 if len(somente_digitos(numero)) == 11 else 2


def decodificar_dados(valor: Any) -> Any:
    """O campo `dados` vem como texto JSON (às vezes vazio)."""
    if isinstance(valor, (dict, list)):
        return valor
    if not valor:
        return {}
    try:
        return json.loads(valor)
    except (TypeError, ValueError):
        return {}


def _mensagens(corpo: Any) -> List[Dict[str, str]]:
    if not isinstance(corpo, dict):
        return []
    saida = []
    for item in corpo.get("mensagens") or []:
        if isinstance(item, dict):
            saida.append({"codigo": str(item.get("codigo") or ""), "texto": str(item.get("texto") or "")})
    return saida


def _sem_acento(texto: str) -> str:
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn").lower()


def _indica_falta_de_autorizacao(mensagens: List[Dict[str, str]]) -> bool:
    for m in mensagens:
        codigo = m["codigo"].lower()
        texto = _sem_acento(m["texto"])
        if "acessonegado" in codigo or "procuraca" in texto or "nao possui autorizacao" in texto:
            return True
    return False


class SerproCliente:
    """Faz as chamadas ao gateway, com token em cache e erros classificados."""

    def __init__(self, config: SerproConfig, *, http_client: Optional[httpx.AsyncClient] = None):
        self.config = config
        self._http = http_client  # injetável nos testes (httpx.MockTransport)
        self._proprio: Optional[httpx.AsyncClient] = None
        self._cm = None
        self._token: Optional[str] = None
        self._jwt: Optional[str] = None
        self._expira_em = 0.0

    async def __aenter__(self) -> "SerproCliente":
        if self._http is None:
            extra: Dict[str, Any] = {}
            if self.config.ssl_context is not None:
                extra["verify"] = self.config.ssl_context
            elif self.config.cert:
                extra["cert"] = self.config.cert
            self._cm = external_client(read_timeout=self.config.timeout, **extra)
            self._proprio = await self._cm.__aenter__()
        return self

    async def __aexit__(self, *exc) -> None:
        if self._cm is not None:
            await self._cm.__aexit__(*exc)
            self._cm = None
            self._proprio = None

    @property
    def _cliente(self) -> httpx.AsyncClient:
        cliente = self._http or self._proprio
        if cliente is None:
            raise RuntimeError("Use 'async with SerproCliente(...)'.")
        return cliente

    async def autenticar(self) -> None:
        if self.config.ambiente == AMBIENTE_TRIAL:
            self._token, self._jwt = TRIAL_TOKEN_PUBLICO, None
            self._expira_em = float("inf")
            return
        if self._token and time.monotonic() < self._expira_em:
            return
        if not self.config.consumer_key or not self.config.consumer_secret:
            raise CredenciaisRecusadas(MSG_CREDENCIAIS_RECUSADAS)
        try:
            resposta = await request_with_retry(
                "POST",
                self.config.auth_url,
                service="serpro",
                idempotent=True,  # client_credentials não muda estado
                client=self._cliente,
                data={"grant_type": "client_credentials"},
                auth=(self.config.consumer_key, self.config.consumer_secret),
                headers={"Role-Type": "TERCEIROS"},
            )
        except (ExternalServiceError, httpx.HTTPError, ssl.SSLError) as exc:
            raise ErroSerpro(MSG_INDISPONIVEL, transitorio=True) from exc
        if resposta.status_code in (400, 401, 403):
            raise CredenciaisRecusadas(MSG_CREDENCIAIS_RECUSADAS, status_http=resposta.status_code)
        if resposta.status_code >= 300:
            raise ErroSerpro(MSG_INDISPONIVEL, transitorio=True, status_http=resposta.status_code)
        try:
            corpo = resposta.json()
            self._token = corpo["access_token"]
        except (ValueError, KeyError, TypeError) as exc:
            raise ErroSerpro(MSG_INDISPONIVEL, transitorio=True) from exc
        self._jwt = corpo.get("jwt_token")
        # Renova 60 s antes do fim anunciado.
        self._expira_em = time.monotonic() + max(int(corpo.get("expires_in", 3600)) - 60, 60)

    def envelope(self, contribuinte: str, id_sistema: str, id_servico: str, dados: str) -> Dict[str, Any]:
        numero = somente_digitos(contribuinte)
        return {
            "contratante": {"numero": somente_digitos(self.config.contratante_cnpj), "tipo": 2},
            "autorPedidoDados": {"numero": somente_digitos(self.config.autor_pedido_cnpj), "tipo": 2},
            "contribuinte": {"numero": numero, "tipo": tipo_documento(numero)},
            "pedidoDados": {
                "idSistema": id_sistema,
                "idServico": id_servico,
                "versaoSistema": "1.0",
                "dados": dados,
            },
        }

    async def chamar(
        self, endpoint: str, contribuinte: str, id_sistema: str, id_servico: str, dados: str = ""
    ) -> Dict[str, Any]:
        """POST no gateway. Devolve {"status_http", "dados" (já decodificado), "mensagens"}."""
        await self.autenticar()
        headers = {"Authorization": f"Bearer {self._token}"}
        if self._jwt:
            headers["jwt_token"] = self._jwt
        url = f"{self.config.base_url.rstrip('/')}/{endpoint.strip('/')}"
        # Todas as chamadas usadas aqui são consultas: repetir não muda nada.
        try:
            resposta = await request_with_retry(
                "POST",
                url,
                service="serpro",
                idempotent=True,
                client=self._cliente,
                json=self.envelope(contribuinte, id_sistema, id_servico, dados),
                headers=headers,
            )
        except (ExternalServiceError, httpx.HTTPError, ssl.SSLError) as exc:
            raise ErroSerpro(MSG_INDISPONIVEL, transitorio=True) from exc

        try:
            corpo = resposta.json() if resposta.content else {}
        except ValueError:
            corpo = {}
        mensagens = _mensagens(corpo)
        codigo = resposta.status_code

        if codigo == 401:
            self._token = None
            raise CredenciaisRecusadas(MSG_CREDENCIAIS_RECUSADAS, status_http=codigo)
        if codigo == 403 or (codigo >= 400 and _indica_falta_de_autorizacao(mensagens)):
            raise AutorizacaoAusente(MSG_AUTORIZACAO_AUSENTE, status_http=codigo)
        if codigo == 429 or codigo >= 500:
            raise ErroSerpro(MSG_INDISPONIVEL, transitorio=True, status_http=codigo)
        if codigo >= 400:
            logger.warning(
                "serpro_recusou servico=%s/%s http=%s codigos=%s",
                id_sistema, id_servico, codigo, [m["codigo"] for m in mensagens],
            )
            raise ErroSerpro(
                "O SERPRO recusou a consulta. Confira o cadastro do cliente e tente de novo.",
                status_http=codigo,
            )
        return {
            "status_http": codigo,
            "dados": decodificar_dados(corpo.get("dados") if isinstance(corpo, dict) else None),
            "mensagens": mensagens,
        }


__all__ = [
    "AMBIENTE_PRODUCAO",
    "AMBIENTE_TRIAL",
    "AutorizacaoAusente",
    "CredenciaisRecusadas",
    "ErroSerpro",
    "MSG_AUTORIZACAO_AUSENTE",
    "MSG_CREDENCIAIS_RECUSADAS",
    "MSG_INDISPONIVEL",
    "PRODUCAO_AUTH_URL",
    "PRODUCAO_BASE_URL",
    "SerproCliente",
    "SerproConfig",
    "TRIAL_BASE_URL",
    "config_trial",
    "decodificar_dados",
    "somente_digitos",
    "tipo_documento",
]
