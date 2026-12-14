"""Versão do leiaute (DPS e eventos) por ambiente — NFS-02 do Lote N1.

Desde 08/12/2026 a produção do Sistema Nacional NFS-e tem dois endpoints em
paralelo (Portal NFS-e, notícia "Releases 1, 2 e 3 da Nota Técnica 009 em
Produção" e página "APIs - Prod. Restrita e Produção"):

- ``/SefinNacional``: leiaute 1.01 (NT 004 + NT 007), mantido durante a
  transição; a data de desligamento sai numa nota técnica futura;
- ``/v2``: só leiaute 1.02 (NT 009).

A produção restrita tem um endpoint só e já recebeu o release 3 da NT 009
(1.02). Por isso o padrão é produção na 1.01 e produção restrita na 1.02, e as
duas versões são configuráveis (``NFSE_VERSAO_DPS_PRODUCAO`` e
``NFSE_VERSAO_DPS_RESTRITA``) para a troca de produção para 1.02 ser só de
configuração depois da homologação.

Grupo IBSCBS: a 1.01 de produção rejeita a DPS que o traz (E1235, falha de
schema); só a 1.02 recebe o grupo. A partir de 01/01/2027 ele é exigido.

Esquemas: o XSD 1.01 vem no pacote ``nfelib``. O XSD 1.02 oficial
(``Esquemas_XSD-v1.02-20261208.zip`` da página "Documentação Atual" do Portal
NFS-e) não está em nenhum pacote Python: os arquivos ficam versionados em
``esquemas_v1_02`` ao lado deste arquivo (ou em ``NFSE_XSD_DIR_V102``). Quando o
governo publicar um pacote novo, troque os arquivos dessa pasta. Sem eles a DPS
1.02 não sai: nada é enviado sem passar no esquema oficial.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.core.config import settings
from app.domain.nfse_nacional.dps import (
    AMBIENTE_PRODUCAO,
    DATA_IBSCBS_OBRIGATORIO,
    VERSOES_SUPORTADAS,
    DpsInvalida,
    aceita_ibscbs,
)
from lxml import etree

__all__ = [
    "DATA_IBSCBS_OBRIGATORIO",
    "EsquemaNaoInstalado",
    "Leiaute",
    "aceita_ibscbs",
    "leiaute_do_ambiente",
    "validar_no_leiaute",
]

PASTA_XSD_V102_PADRAO = Path(__file__).resolve().parent / "esquemas_v1_02"


class EsquemaNaoInstalado(DpsInvalida):
    """O XSD oficial da versão pedida não está disponível: a DPS não sai."""


@dataclass(frozen=True)
class Leiaute:
    versao: str
    ambiente: str  # "1" produção, "2" produção restrita
    url_sefin: str
    url_parametrizacao: str

    @property
    def aceita_ibscbs(self) -> bool:
        return aceita_ibscbs(self.versao)

    @property
    def xsd_dps(self) -> str:
        return f"DPS_v{self.versao}.xsd"

    @property
    def xsd_evento(self) -> str:
        return f"pedRegEvento_v{self.versao}.xsd"


def _versao_valida(versao: str, variavel: str) -> str:
    v = (versao or "").strip()
    if v not in VERSOES_SUPORTADAS:
        raise ValueError(
            f"{variavel}={versao!r} não é aceita; use uma de {', '.join(VERSOES_SUPORTADAS)}."
        )
    return v


def leiaute_do_ambiente(ambiente: str) -> Leiaute:
    """Versão, endpoint da Sefin e da parametrização para o ambiente ("1" ou "2")."""
    if ambiente == AMBIENTE_PRODUCAO:
        versao = _versao_valida(settings.NFSE_VERSAO_DPS_PRODUCAO, "NFSE_VERSAO_DPS_PRODUCAO")
        url = settings.NFSE_SEFIN_URL_PRODUCAO if versao == "1.01" else settings.NFSE_SEFIN_URL_PRODUCAO_V102
        return Leiaute(versao, ambiente, url.rstrip("/"), settings.NFSE_PARAMETRIZACAO_URL_PRODUCAO.rstrip("/"))
    versao = _versao_valida(settings.NFSE_VERSAO_DPS_RESTRITA, "NFSE_VERSAO_DPS_RESTRITA")
    return Leiaute(
        versao,
        ambiente,
        settings.NFSE_SEFIN_URL_RESTRITA.rstrip("/"),
        settings.NFSE_PARAMETRIZACAO_URL_RESTRITA.rstrip("/"),
    )


def _pasta_xsd_v102() -> Path:
    configurada = (settings.NFSE_XSD_DIR_V102 or "").strip()
    return Path(configurada) if configurada else PASTA_XSD_V102_PADRAO


@lru_cache(maxsize=8)
def _schema_em(caminho: str) -> etree.XMLSchema:
    parser = etree.XMLParser(no_network=True, resolve_entities=False, load_dtd=False)
    return etree.XMLSchema(etree.parse(caminho, parser))


def _validar_com(schema: etree.XMLSchema, xml: bytes) -> None:
    doc = etree.fromstring(xml, etree.XMLParser(no_network=True, resolve_entities=False))
    if not schema.validate(doc):
        erros = "; ".join(f"linha {e.line}: {e.message}" for e in list(schema.error_log)[:5])
        raise DpsInvalida(f"XML fora do leiaute oficial {doc.get('versao')}: {erros}")


def validar_no_leiaute(xml: bytes, leiaute: Leiaute, tipo: str = "DPS") -> None:
    """Valida a DPS (``tipo="DPS"``) ou o pedido de evento (``"evento"``) no XSD da versão."""
    nome = leiaute.xsd_dps if tipo == "DPS" else leiaute.xsd_evento
    if leiaute.versao == "1.01":
        from app.domain.nfse_nacional.dps import validar_xml

        validar_xml(xml, nome)
        return
    caminho = _pasta_xsd_v102() / nome
    if not caminho.is_file():
        raise EsquemaNaoInstalado(
            f"O esquema oficial da versão {leiaute.versao} ({nome}) não está instalado no servidor, "
            "então a nota não foi enviada. Instale o pacote de esquemas 1.02 do Portal NFS-e "
            "(roteiro de homologação, passo 2) ou volte este ambiente para a versão 1.01."
        )
    _validar_com(_schema_em(str(caminho)), xml)
