"""Situação fiscal pelo SERPRO Integra Contador (SITFIS), sem robô no e-CAC.

O SITFIS tem dois passos:
1. /Apoiar SITFIS/SOLICITARPROTOCOLO91 → protocoloRelatorio e tempoEspera (ms);
2. /Emitir SITFIS/RELATORIOSITFIS92 com o protocolo → o relatório em PDF
   (base64). Enquanto o relatório não fica pronto o SERPRO devolve de novo um
   tempoEspera; esperamos e pedimos outra vez, até um limite curto. Passado o
   limite, `SitfisEmProcessamento` diz quanto esperar e a fila tenta depois.

O resultado oficial é o PDF. O status "regular" só é dado quando o próprio
relatório traz a frase de que não há pendências; fora isso o status é
"verificar_relatorio" e a tela manda abrir o PDF. Nada é inventado.

Sem procuração do cliente para o escritório, o SERPRO nega o acesso:
`AutorizacaoAusente` (ver serpro_cliente.py).
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, Optional

import httpx

from app.domain.ecac.integrations.base import EcacIntegrationProvider
from app.domain.ecac.integrations.serpro_cliente import (
    ErroSerpro,
    SerproCliente,
    SerproConfig,
    _sem_acento,
)

logger = logging.getLogger(__name__)

SISTEMA_SITFIS = "SITFIS"
SERVICO_PROTOCOLO = "SOLICITARPROTOCOLO91"
SERVICO_RELATORIO = "RELATORIOSITFIS92"

# Espera máxima dentro de uma execução (o resto fica para a fila).
ESPERA_MAX_POR_VEZ_S = 20.0
TENTATIVAS_EMITIR = 4

FRASE_SEM_PENDENCIAS = "nao foram detectadas pendencias"

STATUS_REGULAR = "regular"
STATUS_PENDENTE = "pendente"
STATUS_VERIFICAR = "verificar_relatorio"
STATUS_SEM_AUTORIZACAO = "sem_autorizacao"


class SitfisEmProcessamento(ErroSerpro):
    """O relatório ainda não ficou pronto: tentar de novo em `espera_s`."""

    def __init__(self, espera_s: float):
        super().__init__("O relatório de situação fiscal ainda está sendo gerado.", transitorio=True)
        self.espera_s = espera_s


def _tempo_espera_s(dados: Any) -> float:
    if not isinstance(dados, dict):
        return 0.0
    try:
        return max(float(dados.get("tempoEspera") or 0) / 1000.0, 0.0)
    except (TypeError, ValueError):
        return 0.0


def classificar_relatorio(pdf: bytes) -> str:
    """Lê o texto do PDF oficial e só afirma o que ele diz."""
    try:
        import pdfplumber

        with pdfplumber.open(io.BytesIO(pdf)) as doc:
            texto = "\n".join((pagina.extract_text() or "") for pagina in doc.pages)
    except Exception:  # noqa: BLE001 — PDF ilegível: a pessoa abre e confere
        logger.warning("sitfis_pdf_ilegivel")
        return STATUS_VERIFICAR
    texto = " ".join(_sem_acento(texto).split())
    if FRASE_SEM_PENDENCIAS in texto:
        return STATUS_REGULAR
    if "pendencia -" in texto or "pendencias -" in texto:
        return STATUS_PENDENTE
    return STATUS_VERIFICAR


class IntegraContadorProvider(EcacIntegrationProvider):
    """Consulta o SITFIS de um contribuinte com as credenciais do escritório."""

    def __init__(
        self,
        config: SerproConfig,
        *,
        http_client: Optional[httpx.AsyncClient] = None,
        dormir: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        espera_max_por_vez_s: float = ESPERA_MAX_POR_VEZ_S,
    ):
        self.config = config
        self._http = http_client
        self._dormir = dormir
        self._espera_max = espera_max_por_vez_s

    async def fetch_fiscal_situation(self, cpf_cnpj: str) -> dict:
        async with SerproCliente(self.config, http_client=self._http) as serpro:
            resposta = await serpro.chamar("/Apoiar", cpf_cnpj, SISTEMA_SITFIS, SERVICO_PROTOCOLO, "")
            dados = resposta["dados"] if isinstance(resposta["dados"], dict) else {}
            protocolo = dados.get("protocoloRelatorio")
            if not protocolo:
                raise ErroSerpro("O SERPRO não devolveu o protocolo do relatório. Tente de novo.", transitorio=True)
            espera = _tempo_espera_s(dados)

            pdf_b64: Optional[str] = None
            for _ in range(TENTATIVAS_EMITIR):
                if espera > 0:
                    if espera > self._espera_max:
                        raise SitfisEmProcessamento(espera)
                    await self._dormir(espera)
                resposta = await serpro.chamar(
                    "/Emitir",
                    cpf_cnpj,
                    SISTEMA_SITFIS,
                    SERVICO_RELATORIO,
                    json.dumps({"protocoloRelatorio": protocolo}),
                )
                dados = resposta["dados"] if isinstance(resposta["dados"], dict) else {}
                pdf_b64 = dados.get("pdf") or None
                if pdf_b64:
                    break
                espera = _tempo_espera_s(dados) or 5.0
            if not pdf_b64:
                raise SitfisEmProcessamento(max(espera, 30.0))

        try:
            pdf = base64.b64decode(pdf_b64, validate=False)
        except (ValueError, TypeError) as exc:
            raise ErroSerpro("O relatório veio ilegível do SERPRO. Tente de novo.", transitorio=True) from exc

        return {
            "status_geral": classificar_relatorio(pdf),
            "pendencias": [],
            "debitos": [],
            "certidao_status": None,
            "certidao_validade": None,
            "raw": {
                "provider": "integra_contador",
                "ambiente": self.config.ambiente,
                "simulado": self.config.simulado,
                "relatorio_pdf_base64": pdf_b64,
                "emitido_em": datetime.now(timezone.utc).isoformat(),
            },
        }
