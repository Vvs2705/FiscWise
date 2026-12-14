"""Lote N1 da NFS-e nacional.

NFS-01: antes de emitir, o FiscWise consulta o convênio do município
(API de Parâmetros Municipais do ADN, ``GET /{codigoMunicipio}/convenio``).
Município fora do Emissor Nacional é bloqueado com mensagem clara, sem montar
nem enviar a DPS.

NFS-02: a versão da DPS segue o ambiente. Produção fica na 1.01 (endpoint
/SefinNacional, NT 004 + NT 007); produção restrita vai para a 1.02 (NT 009).
O grupo IBSCBS só entra onde a versão aceita (na 1.01 de produção ele dá a
rejeição E1235) e passa a ser exigido a partir de 01/01/2027.

Tudo sem rede: httpx.MockTransport.
"""

import datetime as dt
import json

import httpx
import pytest
from lxml import etree

from app.core.config import settings
from app.domain.invoices.providers.base import TransientEmissionError
from app.domain.invoices.providers.nfse_nacional import NfseNacionalProvider
from app.domain.nfse_nacional import convenio as convenio_mod
from app.domain.nfse_nacional.cliente import RespostaSefin
from app.domain.nfse_nacional.convenio import interpretar_convenio
from app.domain.nfse_nacional.dps import DpsInvalida, montar_dps, validar_xml
from app.domain.nfse_nacional.eventos import montar_cancelamento
from app.domain.nfse_nacional.leiaute import (
    EsquemaNaoInstalado,
    leiaute_do_ambiente,
    validar_no_leiaute,
)
from tests.test_nfse_nacional import CNPJ, MATERIAL, _dados

NS = "{http://www.sped.fazenda.gov.br/nfse}"
MUNICIPIO = "1400159"

CONVENIO_OK = {
    "mensagem": "Parâmetros do convênio recuperados com sucesso.",
    "parametrosConvenio": {
        "tipoConvenio": 1,
        "aderenteAmbienteNacional": 1,
        "aderenteEmissorNacional": 1,
        "situacaoEmissaoPadraoContribuintesRFB": 1,
        "aderenteMAN": 0,
        "permiteAproveitametoDeCreditos": True,
    },
}


def _convenio(**campos):
    corpo = {"mensagem": CONVENIO_OK["mensagem"], "parametrosConvenio": dict(CONVENIO_OK["parametrosConvenio"])}
    corpo["parametrosConvenio"].update(campos)
    return corpo


@pytest.fixture(autouse=True)
def _limpa_cache_convenio():
    convenio_mod.limpar_cache()
    yield
    convenio_mod.limpar_cache()


@pytest.fixture
def restrita_101(monkeypatch):
    """Emissão na produção restrita com a DPS 1.01 (o XSD 1.02 oficial não
    está no repositório; a verificação do convênio é o que se testa aqui)."""
    monkeypatch.setattr(settings, "NFSE_VERSAO_DPS_RESTRITA", "1.01")


class _Sefin:
    """Transporte falso: responde ao convênio (ADN) e à emissão (Sefin)."""

    def __init__(self, convenio_status=200, convenio_corpo=None, convenio_erro=None):
        self.convenio_status = convenio_status
        self.convenio_corpo = CONVENIO_OK if convenio_corpo is None else convenio_corpo
        self.convenio_erro = convenio_erro
        self.chamadas: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.chamadas.append(f"{request.method} {request.url}")
        if request.url.path.endswith("/convenio"):
            if self.convenio_erro:
                raise self.convenio_erro
            return httpx.Response(self.convenio_status, json=self.convenio_corpo)
        if request.method == "POST" and request.url.path.endswith("/nfse"):
            return httpx.Response(400, json={"erros": [{"Codigo": "E0001", "Descricao": "teste"}]})
        return httpx.Response(404, json={})

    @property
    def enviou_dps(self) -> bool:
        return any(c.startswith("POST") for c in self.chamadas)


def _provider(sefin: _Sefin) -> NfseNacionalProvider:
    return NfseNacionalProvider(transport=httpx.MockTransport(sefin))


# ---------------------------------------------------------------------------
# NFS-01 · convênio do município
# ---------------------------------------------------------------------------

def test_convenio_aderente_ao_emissor_nacional_libera():
    sit = interpretar_convenio(RespostaSefin(200, CONVENIO_OK), MUNICIPIO)
    assert sit.pode_emitir is True
    assert sit.motivo is None


def test_municipio_conveniado_sem_emissor_nacional_e_bloqueado():
    sit = interpretar_convenio(RespostaSefin(200, _convenio(aderenteEmissorNacional=0)), MUNICIPIO)
    assert sit.pode_emitir is False
    assert MUNICIPIO in sit.motivo
    assert "sistema da prefeitura" in sit.motivo


def test_municipio_sem_convenio_404_e_bloqueado():
    sit = interpretar_convenio(RespostaSefin(404, {"mensagem": "Convênio não encontrado."}), MUNICIPIO)
    assert sit.pode_emitir is False
    assert "não aderiu" in sit.motivo


def test_adesao_nao_informada_bloqueia():
    sit = interpretar_convenio(RespostaSefin(200, _convenio(aderenteEmissorNacional=-1)), MUNICIPIO)
    assert sit.pode_emitir is False


def test_fora_do_ambiente_nacional_bloqueia_mesmo_com_emissor():
    sit = interpretar_convenio(RespostaSefin(200, _convenio(aderenteAmbienteNacional=0)), MUNICIPIO)
    assert sit.pode_emitir is False


async def test_emissao_bloqueada_nao_envia_dps(restrita_101):
    sefin = _Sefin(convenio_corpo=_convenio(aderenteEmissorNacional=0))
    res = await _provider(sefin).emit(_dados(), MATERIAL)
    assert res["status"] == "rejected"
    assert res["codigo_rejeicao"] == "MUNICIPIO_FORA_DO_EMISSOR_NACIONAL"
    assert "sistema da prefeitura" in res["descricao"]
    assert not sefin.enviou_dps


async def test_emissao_liberada_segue_para_a_sefin(restrita_101):
    sefin = _Sefin()
    res = await _provider(sefin).emit(_dados(), MATERIAL)
    assert sefin.enviou_dps
    assert res["status"] == "rejected" and res["codigo_rejeicao"] == "E0001"
    consulta = next(c for c in sefin.chamadas if c.endswith("/convenio"))
    assert f"/{MUNICIPIO}/convenio" in consulta
    assert consulta.startswith("GET https://adn.producaorestrita.nfse.gov.br/parametrizacao/")


async def test_convenio_fica_em_cache_entre_emissoes(restrita_101):
    sefin = _Sefin()
    prov = _provider(sefin)
    await prov.emit(_dados(numero_dps="7"), MATERIAL)
    await prov.emit(_dados(numero_dps="8"), MATERIAL)
    assert len([c for c in sefin.chamadas if c.endswith("/convenio")]) == 1


async def test_adn_fora_do_ar_e_transitorio_e_nao_envia(restrita_101):
    sefin = _Sefin(convenio_status=503, convenio_corpo={"mensagem": "indisponível"})
    with pytest.raises(TransientEmissionError):
        await _provider(sefin).emit(_dados(), MATERIAL)
    assert not sefin.enviou_dps


async def test_adn_sem_resposta_e_transitorio(restrita_101):
    sefin = _Sefin(convenio_erro=httpx.ConnectTimeout("tempo esgotado"))
    with pytest.raises(TransientEmissionError):
        await _provider(sefin).emit(_dados(), MATERIAL)
    assert not sefin.enviou_dps


async def test_falha_transitoria_nao_fica_em_cache(restrita_101):
    sefin = _Sefin(convenio_status=503, convenio_corpo={})
    prov = _provider(sefin)
    with pytest.raises(TransientEmissionError):
        await prov.emit(_dados(), MATERIAL)
    sefin.convenio_status, sefin.convenio_corpo = 200, CONVENIO_OK
    await prov.emit(_dados(), MATERIAL)
    assert sefin.enviou_dps


async def test_verificacao_desligavel_por_configuracao(monkeypatch, restrita_101):
    monkeypatch.setattr(settings, "NFSE_VERIFICAR_CONVENIO", False)
    sefin = _Sefin(convenio_corpo=_convenio(aderenteEmissorNacional=0))
    await _provider(sefin).emit(_dados(), MATERIAL)
    assert not any(c.endswith("/convenio") for c in sefin.chamadas)
    assert sefin.enviou_dps


async def test_testar_conexao_informa_o_convenio(restrita_101):
    sefin = _Sefin(convenio_corpo=_convenio(aderenteEmissorNacional=0))
    emissor = {"cnpj": CNPJ, "municipio_ibge": MUNICIPIO}
    res = await _provider(sefin).testar_conexao(MATERIAL, emissor)
    assert res["detalhes"]["convenio"]["pode_emitir"] is False
    assert "sistema da prefeitura" in res["detalhes"]["convenio"]["motivo"]


# ---------------------------------------------------------------------------
# NFS-02 · versão da DPS por ambiente e grupo IBSCBS
# ---------------------------------------------------------------------------

def test_producao_usa_1_01_no_endpoint_antigo():
    lei = leiaute_do_ambiente("1")
    assert lei.versao == "1.01"
    assert lei.url_sefin == "https://sefin.nfse.gov.br/SefinNacional"
    assert lei.aceita_ibscbs is False


def test_producao_restrita_usa_1_02():
    lei = leiaute_do_ambiente("2")
    assert lei.versao == "1.02"
    assert lei.url_sefin == "https://sefin.producaorestrita.nfse.gov.br/API/SefinNacional"
    assert lei.aceita_ibscbs is True


def test_producao_na_1_02_vai_para_o_endpoint_v2(monkeypatch):
    monkeypatch.setattr(settings, "NFSE_VERSAO_DPS_PRODUCAO", "1.02")
    assert leiaute_do_ambiente("1").url_sefin == "https://sefin.nfse.gov.br/v2"


def test_versao_desconhecida_e_recusada(monkeypatch):
    monkeypatch.setattr(settings, "NFSE_VERSAO_DPS_PRODUCAO", "1.00")
    with pytest.raises(ValueError):
        leiaute_do_ambiente("1")


IBSCBS = {"cst": "000", "cclasstrib": "000001", "cindop": "030101", "ind_dest": "0"}


def test_dps_1_02_leva_a_versao_e_o_grupo_ibscbs():
    dps = montar_dps(_dados(ibscbs=IBSCBS), versao="1.02")
    raiz = etree.fromstring(dps.xml)
    assert raiz.get("versao") == "1.02"
    inf = raiz.find(f"{NS}infDPS")
    grupo = inf.find(f"{NS}IBSCBS")
    assert grupo is not None
    assert grupo.findtext(f"{NS}cIndOp") == "030101"
    # XSD 1.02: indDest saiu do grupo e fica em infDPS, depois de toma.
    assert grupo.find(f"{NS}indDest") is None
    filhos = [etree.QName(e).localname for e in inf]
    assert inf.findtext(f"{NS}indDest") == "0"
    assert filhos.index("indDest") == filhos.index("toma") + 1
    # NT 009 item 2.16: CST e cClassTrib direto em valores/trib, sem gIBSCBS.
    assert grupo.findtext(f"{NS}valores/{NS}trib/{NS}CST") == "000"
    assert grupo.findtext(f"{NS}valores/{NS}trib/{NS}cClassTrib") == "000001"
    assert grupo.find(f"{NS}valores/{NS}trib/{NS}gIBSCBS") is None
    assert filhos.index("IBSCBS") == filhos.index("valores") + 1


def test_dps_1_01_nunca_leva_ibscbs_nem_inddest_e_avisa():
    dps = montar_dps(_dados(ibscbs=IBSCBS), versao="1.01")
    raiz = etree.fromstring(dps.xml)
    assert raiz.get("versao") == "1.01"
    assert raiz.find(f"{NS}infDPS/{NS}IBSCBS") is None
    assert raiz.find(f"{NS}infDPS/{NS}indDest") is None
    assert any("E1235" in a for a in dps.avisos)
    validar_xml(dps.xml)


@pytest.mark.parametrize("extra", [{}, {"ibscbs": IBSCBS}, {"ibscbs": {**IBSCBS, "ind_final": "1"}},
                                   {"tomador_cpf_cnpj": None, "tomador_nome": None, "tomador_email": None}])
def test_dps_1_02_valida_no_xsd_oficial(extra):
    validar_no_leiaute(montar_dps(_dados(**extra), versao="1.02").xml, leiaute_do_ambiente("2"), "DPS")


def test_dps_1_02_assinada_continua_valida_no_xsd_oficial():
    from app.domain.nfse_nacional.assinatura import assinar_xml

    dps = montar_dps(_dados(ibscbs=IBSCBS), versao="1.02")
    assinado = assinar_xml(dps.xml, referencia_id=dps.id_dps, chave_pem=MATERIAL.chave_pem, cert_pem=MATERIAL.cert_pem)
    validar_no_leiaute(assinado, leiaute_do_ambiente("2"), "DPS")


def test_cancelamento_1_02_valida_no_xsd_oficial():
    ev = montar_cancelamento(
        chave_acesso="1400159" + "1" + "2" + CNPJ + "0" * 22 + "A1B2" + "0",
        documento_autor=CNPJ,
        motivo="Erro na emissão da nota de teste",
        versao="1.02",
    )
    validar_no_leiaute(ev.xml, leiaute_do_ambiente("2"), "evento")


def test_destinatario_diferente_do_tomador_ainda_nao_sai():
    with pytest.raises(DpsInvalida, match="indDest"):
        montar_dps(_dados(ind_dest="1"), versao="1.02")


def test_ibscbs_obrigatorio_a_partir_de_2027_na_1_02():
    with pytest.raises(DpsInvalida, match="01/01/2027"):
        montar_dps(_dados(competencia=dt.date(2027, 1, 5)), versao="1.02")
    # Antes de 2027 a DPS 1.02 sai sem o grupo.
    dps = montar_dps(_dados(competencia=dt.date(2026, 12, 20)), versao="1.02")
    assert etree.fromstring(dps.xml).find(f"{NS}infDPS/{NS}IBSCBS") is None


def test_1_01_em_2027_avisa_que_precisa_migrar():
    dps = montar_dps(_dados(competencia=dt.date(2027, 1, 5)), versao="1.01")
    assert any("1.02" in a for a in dps.avisos)


def test_ibscbs_incompleto_e_recusado():
    with pytest.raises(DpsInvalida, match="cClassTrib"):
        montar_dps(_dados(ibscbs={"cst": "000"}), versao="1.02")


def test_cancelamento_segue_a_versao():
    ev = montar_cancelamento(
        chave_acesso="1400159" + "1" + "2" + CNPJ + "0" * 27,
        documento_autor=CNPJ,
        motivo="Erro na emissão da nota de teste",
        versao="1.02",
    )
    assert etree.fromstring(ev.xml).get("versao") == "1.02"


def test_validacao_1_02_sem_esquema_instalado_bloqueia_com_mensagem(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "NFSE_XSD_DIR_V102", str(tmp_path))
    lei = leiaute_do_ambiente("2")
    dps = montar_dps(_dados(), versao="1.02")
    with pytest.raises(EsquemaNaoInstalado, match="1.02"):
        validar_no_leiaute(dps.xml, lei, "DPS")


def test_validacao_1_01_usa_o_xsd_empacotado():
    lei = leiaute_do_ambiente("1")
    validar_no_leiaute(montar_dps(_dados(), versao="1.01").xml, lei, "DPS")


async def test_restrita_sem_esquema_1_02_nao_envia(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "NFSE_XSD_DIR_V102", str(tmp_path))
    sefin = _Sefin()
    res = await _provider(sefin).emit(_dados(), MATERIAL)
    assert res["status"] == "rejected"
    assert "1.02" in res["descricao"]
    assert not sefin.enviou_dps


async def test_producao_envia_1_01_para_o_endpoint_antigo(monkeypatch):
    monkeypatch.setattr(settings, "NFSE_AMBIENTE", "producao")
    enviados = []

    def transporte(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/convenio"):
            return httpx.Response(200, json=CONVENIO_OK)
        enviados.append(str(request.url))
        return httpx.Response(400, json={"erros": [{"Codigo": "E0001", "Descricao": "teste"}]})

    prov = NfseNacionalProvider(transport=httpx.MockTransport(transporte))
    await prov.emit(_dados(ibscbs=IBSCBS), MATERIAL)
    assert enviados == ["https://sefin.nfse.gov.br/SefinNacional/nfse"]


# ---------------------------------------------------------------------------
# NFS-03 · roteiro de homologação (linha de comando)
# ---------------------------------------------------------------------------

def _pfx(tmp_path, senha="senha-de-teste"):
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import (
        BestAvailableEncryption,
        load_pem_private_key,
        pkcs12,
    )

    cert = x509.load_pem_x509_certificate(MATERIAL.cert_pem)
    chave = load_pem_private_key(MATERIAL.chave_pem, None)
    caminho = tmp_path / "teste.pfx"
    caminho.write_bytes(
        pkcs12.serialize_key_and_certificates(b"teste", chave, cert, None, BestAvailableEncryption(senha.encode()))
    )
    return str(caminho), senha


def test_homologacao_recusa_producao(monkeypatch, tmp_path):
    from app.domain.nfse_nacional import homologacao

    monkeypatch.setattr(settings, "NFSE_AMBIENTE", "producao")
    assert homologacao.main(["conexao", "--pfx", str(tmp_path / "nao-existe.pfx"), "--municipio", MUNICIPIO]) == 2


def test_homologacao_conexao_mostra_convenio_e_versao(monkeypatch, tmp_path, capsys):
    from app.domain.invoices.providers import nfse_nacional as prov_mod
    from app.domain.nfse_nacional import homologacao

    caminho, senha = _pfx(tmp_path)
    monkeypatch.setenv("NFSE_PFX_SENHA", senha)
    # O certificado de teste não é ICP-Brasil; a conferência real recusa (ver abaixo).
    from types import SimpleNamespace

    from app.domain.certificados import validacao

    monkeypatch.setattr(validacao, "conferir", lambda conteudo, s: SimpleNamespace(documento=CNPJ))
    sefin = _Sefin()
    classe = prov_mod.NfseNacionalProvider
    monkeypatch.setattr(prov_mod, "NfseNacionalProvider", lambda: classe(transport=httpx.MockTransport(sefin)))
    codigo = homologacao.main(["conexao", "--pfx", caminho, "--cnpj", CNPJ, "--municipio", MUNICIPIO])
    saida = capsys.readouterr().out
    assert codigo == 0
    assert '"versao_leiaute": "1.02"' in saida
    assert '"pode_emitir": true' in saida
    assert senha not in saida
    assert "PRIVATE KEY" not in saida


def test_homologacao_recusa_certificado_fora_da_icp(tmp_path, monkeypatch, capsys):
    from app.domain.nfse_nacional import homologacao

    caminho, senha = _pfx(tmp_path)
    monkeypatch.setenv("NFSE_PFX_SENHA", senha)
    assert homologacao.main(["conexao", "--pfx", caminho, "--municipio", MUNICIPIO]) == 1
    assert "ICP-Brasil" in capsys.readouterr().out


async def test_restrita_envia_dps_1_02_validada_e_assinada():
    from app.domain.nfse_nacional.cliente import de_gzip_b64

    enviados = []

    def transporte(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/convenio"):
            return httpx.Response(200, json=CONVENIO_OK)
        enviados.append(de_gzip_b64(json.loads(request.content)["dpsXmlGZipB64"]))
        return httpx.Response(400, json={"erros": [{"Codigo": "E0001", "Descricao": "teste"}]})

    prov = NfseNacionalProvider(transport=httpx.MockTransport(transporte))
    await prov.emit(_dados(ibscbs=IBSCBS), MATERIAL)
    assert len(enviados) == 1
    raiz = etree.fromstring(enviados[0])
    assert raiz.get("versao") == "1.02"
    assert raiz.find(f"{NS}infDPS/{NS}IBSCBS") is not None
    validar_no_leiaute(enviados[0], leiaute_do_ambiente("2"), "DPS")
