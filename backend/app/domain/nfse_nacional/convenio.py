"""Convênio do município com o Sistema Nacional NFS-e — NFS-01 do Lote N1.

Antes de emitir, o FiscWise consulta os parâmetros do convênio do município
(API de Parâmetros Municipais do ADN, ``GET /{codigoMunicipio}/convenio``).
Pela decisão D-14 o FiscWise emite só pelo emissor próprio do padrão nacional:
município que não usa o Emissor Nacional é bloqueado com mensagem clara, sem
montar, assinar nem enviar a DPS.

Resposta (200): ``{"mensagem": ..., "parametrosConvenio": {"tipoConvenio",
"aderenteAmbienteNacional", "aderenteEmissorNacional",
"situacaoEmissaoPadraoContribuintesRFB", "aderenteMAN",
"permiteAproveitametoDeCreditos"}}``; os indicadores valem 1 (sim), 0 (não)
ou -1 (não informado). Município sem convênio responde 404.

Regra: só libera com ``aderenteAmbienteNacional == 1`` e
``aderenteEmissorNacional == 1``. Qualquer outro valor bloqueia: na dúvida a
nota não sai, e a mensagem diz o porquê.

O resultado fica em cache por município e ambiente (dado público da
prefeitura, não do escritório). Falha de rede ou 5xx não entra no cache e vira
erro transitório: a emissão tenta de novo depois, sem enviar nada.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from app.core.config import settings
from app.domain.nfse_nacional.cliente import (
    ClienteNfseNacional,
    ErroConexaoNfse,
    RespostaSefin,
)

CODIGO_BLOQUEIO = "MUNICIPIO_FORA_DO_EMISSOR_NACIONAL"

SIM = 1


@dataclass(frozen=True)
class SituacaoConvenio:
    municipio: str
    pode_emitir: bool
    motivo: str | None = None
    http_status: int | None = None
    parametros: dict = field(default_factory=dict)

    def como_dict(self) -> dict:
        return {
            "municipio": self.municipio,
            "pode_emitir": self.pode_emitir,
            "motivo": self.motivo,
            "http_status": self.http_status,
            "parametros": dict(self.parametros),
        }


class ConvenioIndisponivel(RuntimeError):
    """Não deu para saber o convênio agora (rede, 5xx): tentar de novo depois."""


class CertificadoRecusadoNoConvenio(RuntimeError):
    """O ADN recusou o certificado (401/403) na consulta do convênio."""


def _inteiro(valor: Any) -> int | None:
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def interpretar_convenio(resp: RespostaSefin, municipio: str) -> SituacaoConvenio:
    """Transforma a resposta do ADN em libera/bloqueia com o motivo em português."""
    if resp.status_code == 404:
        return SituacaoConvenio(
            municipio,
            False,
            f"O município {municipio} não aderiu ao Sistema Nacional NFS-e. A nota desse município é "
            "emitida no sistema da prefeitura; o FiscWise só emite pelo Emissor Nacional.",
            404,
        )
    if resp.status_code >= 500:
        raise ConvenioIndisponivel("A consulta do convênio do município está indisponível agora.")
    if resp.status_code in (401, 403, 495, 496):
        raise CertificadoRecusadoNoConvenio(
            "O Sistema Nacional recusou o certificado na consulta do convênio do município."
        )
    if not resp.ok:
        return SituacaoConvenio(
            municipio,
            False,
            f"Não foi possível confirmar o convênio do município {municipio} com o Sistema Nacional "
            f"(resposta {resp.status_code}). Confira o código IBGE do município no cadastro do emissor.",
            resp.status_code,
        )

    bruto = resp.campo("parametrosConvenio")
    parametros = bruto if isinstance(bruto, dict) else {}
    ambiente = _inteiro(parametros.get("aderenteAmbienteNacional"))
    emissor = _inteiro(parametros.get("aderenteEmissorNacional"))
    resumo = {
        chave: parametros.get(chave)
        for chave in (
            "tipoConvenio",
            "aderenteAmbienteNacional",
            "aderenteEmissorNacional",
            "situacaoEmissaoPadraoContribuintesRFB",
        )
        if chave in parametros
    }
    if ambiente == SIM and emissor == SIM:
        return SituacaoConvenio(municipio, True, None, resp.status_code, resumo)
    if ambiente is not None and ambiente != SIM and ambiente != -1:
        motivo = (
            f"O município {municipio} não participa do Ambiente de Dados Nacional da NFS-e. A nota "
            "desse município é emitida no sistema da prefeitura; o FiscWise só emite pelo Emissor Nacional."
        )
    elif emissor == 0:
        motivo = (
            f"O município {municipio} é conveniado ao Sistema Nacional, mas não usa o Emissor Nacional: "
            "a nota desse município é emitida no sistema da prefeitura. O FiscWise só emite pelo "
            "Emissor Nacional."
        )
    else:
        motivo = (
            f"O convênio do município {municipio} não informa a adesão ao Emissor Nacional. Por "
            "segurança a nota não foi enviada; confirme com a prefeitura onde a NFS-e deve ser emitida."
        )
    return SituacaoConvenio(municipio, False, motivo, resp.status_code, resumo)


# Cache simples por processo: {(url_base, municipio): (expira_em, situacao)}.
_cache: dict[tuple[str, str], tuple[float, SituacaoConvenio]] = {}


def limpar_cache() -> None:
    _cache.clear()


async def verificar_convenio(cliente: ClienteNfseNacional, municipio: str) -> SituacaoConvenio:
    """Consulta (ou lê do cache) o convênio do município.

    Levanta ``ConvenioIndisponivel`` quando não dá para saber agora e
    ``CertificadoRecusadoNoConvenio`` quando o certificado foi recusado.
    """
    chave = (cliente.base_url, municipio)
    agora = time.monotonic()
    guardado = _cache.get(chave)
    if guardado and guardado[0] > agora:
        return guardado[1]
    try:
        resp = await cliente.consultar_convenio(municipio)
    except ErroConexaoNfse as exc:
        if exc.certificado_recusado:
            raise CertificadoRecusadoNoConvenio(str(exc)) from exc
        raise ConvenioIndisponivel(str(exc)) from exc
    situacao = interpretar_convenio(resp, municipio)
    _cache[chave] = (agora + float(settings.NFSE_CONVENIO_CACHE_SEGUNDOS), situacao)
    return situacao
