"""Caixa Postal do e-CAC pelo SERPRO Integra Contador (CXP-01).

Fluxo por sincronização, para cada contribuinte (cliente ativo com CPF/CNPJ):
1. /Monitorar CAIXAPOSTAL/INNOVAMSG63: indicador de mensagens novas
   (0 = nenhuma, 1 = uma, 2 = várias). Sem novidade, não lista nada: cada
   chamada ao SERPRO é cobrada do escritório.
2. Só com novidade: /Consultar CAIXAPOSTAL/MSGCONTRIBUINTE61 com as não
   lidas (statusLeitura 2) e mapeia cada mensagem para o contrato do
   `FiscalMailboxService.sync_messages` (idempotente por `external_id`).

Só a Caixa Postal da Receita Federal: nenhum estado tem API oficial de DTE,
então nada de DTE estadual aqui.

Falha num contribuinte (inclusive sem procuração) é registrada e os demais
seguem (sincronização parcial é melhor que nenhuma).
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

from app.core.log_seguro import mask_documento
from app.domain.ecac.integrations.serpro_cliente import (
    AutorizacaoAusente,
    CredenciaisRecusadas,
    SerproCliente,
    SerproConfig,
)
from app.domain.fiscal_mailbox.integrations.base import FiscalMailboxProvider

logger = logging.getLogger(__name__)

CAIXA_POSTAL_SYSTEM = "CAIXAPOSTAL"
LIST_MESSAGES_SERVICE = "MSGCONTRIBUINTE61"
NEW_MESSAGES_INDICATOR_SERVICE = "INNOVAMSG63"
STATUS_LEITURA_NAO_LIDAS = 2
# Consultas simultâneas por lote (gentil com a cota do SERPRO).
_SERPRO_CONCURRENCY = 4

# relevancia do Integra Contador: 1 = sem relevância, 2 = com relevância.
_RELEVANCE_TO_RISK = {
    "2": "high",
    "1": "low",
}


def _digits(value: str) -> str:
    return "".join(ch for ch in (value or "") if ch.isdigit())


def _parse_serpro_date(value: Any) -> Optional[str]:
    """Normalise SERPRO date formats (yyyyMMdd / yyyyMMddHHmmss / ISO) to ISO-8601 UTC."""
    if not value:
        return None
    raw = str(value).strip()
    for fmt in ("%Y%m%d%H%M%S", "%Y%m%d", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y"):
        try:
            return datetime.strptime(raw, fmt).replace(tzinfo=timezone.utc).isoformat()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).isoformat()
    except ValueError:
        logger.warning("Data do SERPRO ilegível")
        return None


def _conteudo(dados: Any) -> List[Any]:
    if isinstance(dados, dict):
        valor = dados.get("conteudo")
        if isinstance(valor, list):
            return valor
    return []


def has_new_messages(dados: Any) -> bool:
    """Lê o indicador do INNOVAMSG63. Na dúvida, considera que há novidade."""
    itens = _conteudo(dados)
    if not itens or not isinstance(itens[0], dict):
        return True
    indicador = str(itens[0].get("indicadorMensagensNovas", "")).strip()
    if indicador == "0":
        return False
    return True


def extract_messages(dados: Any) -> List[Dict[str, Any]]:
    """Mensagens do MSGCONTRIBUINTE61 (conteudo[].listaMensagens[]).

    Aceita também formatos mais simples (lista direta ou "mensagens")."""
    if isinstance(dados, list):
        return [m for m in dados if isinstance(m, dict)]
    if not isinstance(dados, dict):
        return []
    saida: List[Dict[str, Any]] = []
    for item in _conteudo(dados):
        if isinstance(item, dict) and isinstance(item.get("listaMensagens"), list):
            saida.extend(m for m in item["listaMensagens"] if isinstance(m, dict))
    if saida:
        return saida
    for key in ("mensagens", "listaMensagens"):
        value = dados.get(key)
        if isinstance(value, list):
            return [m for m in value if isinstance(m, dict)]
    return []


def _subject(raw: Dict[str, Any]) -> str:
    modelo = raw.get("assuntoModelo") or raw.get("assunto") or raw.get("assuntoMensagem")
    if not modelo:
        return "(sem assunto)"
    parametro = raw.get("valorParametroAssunto")
    if parametro:
        modelo = str(modelo).replace("++VARIAVEL++", str(parametro))
    return str(modelo)


class SerproIntegraContadorProvider(FiscalMailboxProvider):
    """Busca as mensagens da Caixa Postal do e-CAC pelo SERPRO Integra Contador."""

    def __init__(
        self,
        contribuintes: List[Dict[str, str]],
        config: SerproConfig,
        *,
        http_client: Optional[httpx.AsyncClient] = None,
    ):
        self.contribuintes = contribuintes
        self.config = config
        # Injetável nos testes (httpx.MockTransport); fechado por quem passou.
        self._external_client = http_client

    async def fetch_messages(self, tenant_id: str) -> List[Dict[str, Any]]:
        targets = [(c, _digits(c.get("cnpj", ""))) for c in self.contribuintes]
        targets = [(c, doc) for c, doc in targets if doc]
        if not targets:
            return []

        async with SerproCliente(self.config, http_client=self._external_client) as serpro:
            # Token uma vez antes do lote: evita N pedidos de token concorrentes.
            try:
                await serpro.autenticar()
            except Exception:
                logger.exception("SERPRO: falha ao obter token (tenant=%s)", tenant_id)
                return []

            sem = asyncio.Semaphore(_SERPRO_CONCURRENCY)

            async def _one(doc: str) -> Optional[List[Dict[str, Any]]]:
                async with sem:
                    try:
                        return await self._fetch_one(serpro, doc)
                    except AutorizacaoAusente:
                        logger.warning(
                            "SERPRO caixa postal sem procuração (tenant=%s contribuinte=%s)",
                            tenant_id, mask_documento(doc),
                        )
                        return None
                    except CredenciaisRecusadas:
                        logger.warning("SERPRO recusou as credenciais (tenant=%s)", tenant_id)
                        return None
                    except Exception:
                        logger.exception(
                            "SERPRO caixa postal falhou (tenant=%s contribuinte=%s)",
                            tenant_id, mask_documento(doc),
                        )
                        return None

            results = await asyncio.gather(*(_one(doc) for _, doc in targets))

        messages: List[Dict[str, Any]] = []
        for (contribuinte, _), raw_list in zip(targets, results):  # ordem preservada
            for raw in raw_list or []:
                mapped = self._map_message(raw, contribuinte)
                if mapped:
                    messages.append(mapped)
        return messages

    async def _fetch_one(self, serpro: SerproCliente, doc: str) -> List[Dict[str, Any]]:
        indicador = await serpro.chamar(
            "/Monitorar", doc, CAIXA_POSTAL_SYSTEM, NEW_MESSAGES_INDICATOR_SERVICE, ""
        )
        if not has_new_messages(indicador["dados"]):
            return []
        lista = await serpro.chamar(
            "/Consultar",
            doc,
            CAIXA_POSTAL_SYSTEM,
            LIST_MESSAGES_SERVICE,
            json.dumps({"statusLeitura": STATUS_LEITURA_NAO_LIDAS, "indicadorPagina": 0}),
        )
        return extract_messages(lista["dados"])

    def _map_message(self, raw: Dict[str, Any], contribuinte: Dict[str, str]) -> Optional[Dict[str, Any]]:
        doc = _digits(contribuinte.get("cnpj", ""))
        message_id = raw.get("isn") or raw.get("isnMensagem") or raw.get("id")
        if not message_id:
            logger.warning("Mensagem do SERPRO sem id ignorada (contribuinte=%s)", mask_documento(doc))
            return None

        relevance = str(raw.get("relevancia", "")).strip()
        envio = raw.get("dataEnvio") or raw.get("dataRecebimento")
        if envio and raw.get("horaEnvio") and len(str(envio)) == 8:
            envio = f"{envio}{str(raw['horaEnvio']).zfill(6)[:6]}"

        return {
            "external_id": f"serpro-{doc}-{message_id}",
            "client_name": contribuinte.get("name"),
            "client_cnpj": contribuinte.get("cnpj"),
            "subject": _subject(raw),
            "summary": raw.get("resumo") or raw.get("descricao"),
            "body": raw.get("corpo") or (raw.get("conteudo") if isinstance(raw.get("conteudo"), str) else None),
            "organ": raw.get("descricaoOrigem") or raw.get("origem") or raw.get("orgao") or "Receita Federal",
            "received_at": _parse_serpro_date(envio),
            "deadline": _parse_serpro_date(raw.get("prazo") or raw.get("dataLimite")),
            "risk": _RELEVANCE_TO_RISK.get(relevance, "none"),
            "tags": [t for t in [raw.get("sistema"), raw.get("codigoSistemaRemetente"), raw.get("categoria")] if t],
        }
