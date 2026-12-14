"""Lote N2: e-CAC (SITFIS) e credenciais do SERPRO por escritório.

ECAC-01: o SITFIS em dois passos (protocolo, relatório), com espera pedida
pelo SERPRO e falta de procuração tratada; ambiente trial só fora de produção.
ECAC-02: credenciais por escritório, cifradas como o cofre A1, só para
responsável/administrador, nunca devolvidas pela API.

Nada aqui fala com o SERPRO de verdade: httpx.MockTransport.
"""

from __future__ import annotations

import base64
import json
import os
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.domain.certificados import cofre
from app.domain.certificados.models import CertificadoA1
from app.domain.ecac import serpro_credenciais
from app.domain.ecac.integrations import integra_contador as ic
from app.domain.ecac.integrations.serpro_cliente import (
    TRIAL_BASE_URL,
    AutorizacaoAusente,
    SerproConfig,
    config_trial,
)
from app.domain.ecac.models import EcacFiscalSituation, SerproCredencial
from app.models.user import UserRole
from app.services.job_queue import run_pending

CNPJ_ESCRITORIO = "11222333000181"


def _pdf(texto: str) -> bytes:
    from fpdf import FPDF

    doc = FPDF()
    doc.add_page()
    doc.set_font("Helvetica", size=10)
    doc.multi_cell(0, 6, texto)
    return bytes(doc.output())


PDF_REGULAR = _pdf(
    "Relatório de Situação Fiscal. Não foram detectadas pendências/exigibilidades "
    "suspensas nos controles da Receita Federal e da Procuradoria-Geral da Fazenda Nacional."
)


def _config_producao() -> SerproConfig:
    return SerproConfig(
        ambiente="producao",
        base_url="https://gw.test/v1",
        auth_url="https://auth.test/authenticate",
        contratante_cnpj=CNPJ_ESCRITORIO,
        autor_pedido_cnpj=CNPJ_ESCRITORIO,
        consumer_key="chave-teste",
        consumer_secret="segredo-teste",
    )


@pytest.fixture
def chave_cofre(monkeypatch):
    monkeypatch.setattr(
        settings, "CERT_ENCRYPTION_KEY", base64.b64encode(os.urandom(32)).decode(), raising=False
    )


# ── ECAC-01: SITFIS ─────────────────────────────────────────────────────────

async def test_sitfis_dois_passos_com_espera():
    chamadas: list = []
    emitir = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        caminho = request.url.path.rsplit("/", 1)[-1]
        chamadas.append(caminho)
        if caminho == "authenticate":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        envelope = json.loads(request.content)
        assert envelope["contribuinte"] == {"numero": "12345678000190", "tipo": 2}
        assert envelope["pedidoDados"]["idSistema"] == "SITFIS"
        if caminho == "Apoiar":
            assert envelope["pedidoDados"]["idServico"] == "SOLICITARPROTOCOLO91"
            dados = {"protocoloRelatorio": "PROTO-1", "tempoEspera": 2000}
            return httpx.Response(200, json={"status": 200, "dados": json.dumps(dados)})
        assert caminho == "Emitir"
        assert envelope["pedidoDados"]["idServico"] == "RELATORIOSITFIS92"
        assert json.loads(envelope["pedidoDados"]["dados"]) == {"protocoloRelatorio": "PROTO-1"}
        emitir["n"] += 1
        if emitir["n"] == 1:  # ainda processando
            return httpx.Response(202, json={"status": 202, "dados": json.dumps({"tempoEspera": 1000})})
        dados = {"pdf": base64.b64encode(PDF_REGULAR).decode()}
        return httpx.Response(200, json={"status": 200, "dados": json.dumps(dados)})

    esperas: list = []

    async def dormir(s):
        esperas.append(s)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        provider = ic.IntegraContadorProvider(_config_producao(), http_client=http, dormir=dormir)
        dados = await provider.fetch_fiscal_situation("12.345.678/0001-90")

    assert chamadas == ["authenticate", "Apoiar", "Emitir", "Emitir"]
    assert esperas == [2.0, 1.0]
    assert dados["status_geral"] == "regular"
    assert base64.b64decode(dados["raw"]["relatorio_pdf_base64"]) == PDF_REGULAR
    assert dados["raw"]["simulado"] is False


async def test_sitfis_espera_longa_volta_para_a_fila():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/authenticate"):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        dados = {"protocoloRelatorio": "P", "tempoEspera": 120000}
        return httpx.Response(200, json={"dados": json.dumps(dados)})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        provider = ic.IntegraContadorProvider(_config_producao(), http_client=http)
        with pytest.raises(ic.SitfisEmProcessamento) as exc:
            await provider.fetch_fiscal_situation("12345678000190")
    assert exc.value.espera_s == 120.0


async def test_sitfis_sem_procuracao():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/authenticate"):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        return httpx.Response(
            403, json={"mensagens": [{"codigo": "[AcessoNegado-ICGERENCIADOR-022]", "texto": "Sem procuração."}]}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        provider = ic.IntegraContadorProvider(_config_producao(), http_client=http)
        with pytest.raises(AutorizacaoAusente):
            await provider.fetch_fiscal_situation("12345678000190")


async def test_trial_usa_token_publico_sem_oauth():
    vistos: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        vistos.append(str(request.url))
        assert request.headers["Authorization"].startswith("Bearer ")
        if request.url.path.endswith("/Apoiar"):
            return httpx.Response(200, json={"dados": json.dumps({"protocoloRelatorio": "P"})})
        return httpx.Response(200, json={"dados": json.dumps({"pdf": base64.b64encode(b"%PDF-x").decode()})})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        dados = await ic.IntegraContadorProvider(config_trial(), http_client=http).fetch_fiscal_situation(
            "12345678000190"
        )
    assert all(u.startswith(TRIAL_BASE_URL) for u in vistos)  # nenhum pedido de token
    assert dados["raw"]["simulado"] is True
    assert dados["status_geral"] == "verificar_relatorio"  # PDF sem a frase oficial


def test_classificacao_so_afirma_o_que_o_relatorio_diz():
    assert ic.classificar_relatorio(PDF_REGULAR) == "regular"
    assert ic.classificar_relatorio(_pdf("Pendência - Débito (SIEF)")) == "pendente"
    assert ic.classificar_relatorio(_pdf("Outro texto qualquer")) == "verificar_relatorio"
    assert ic.classificar_relatorio(b"nao e pdf") == "verificar_relatorio"


async def test_trial_recusado_em_producao(monkeypatch):
    monkeypatch.setattr(settings, "SERPRO_AMBIENTE", "trial")
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with pytest.raises(serpro_credenciais.SerproNaoConfigurado):
        await serpro_credenciais.carregar_config(None, uuid.uuid4())


# ── Fila e API do e-CAC ─────────────────────────────────────────────────────

async def test_refresh_enfileira_e_guarda_relatorio(client_with_auth_a, test_db, monkeypatch):
    http, _, client, _ = client_with_auth_a
    client.document = "12345678000190"
    await test_db.commit()
    monkeypatch.setattr(settings, "ECAC_PROVIDER", "integra_contador")
    monkeypatch.setattr(settings, "SERPRO_AMBIENTE", "trial")

    async def falso(self, cpf_cnpj):
        assert self.config.simulado
        return {
            "status_geral": "regular",
            "raw": {"provider": "integra_contador", "simulado": True,
                    "relatorio_pdf_base64": base64.b64encode(PDF_REGULAR).decode()},
        }

    monkeypatch.setattr(ic.IntegraContadorProvider, "fetch_fiscal_situation", falso)

    r = http.post(f"/api/v1/ecac/fiscal-situation/{client.id}/refresh")
    assert r.status_code == 200, r.text
    assert (await run_pending(test_db))["done"] == 1

    dados = http.get(f"/api/v1/ecac/fiscal-situation/{client.id}").json()
    assert dados["status_geral"] == "regular"
    assert dados["tem_relatorio"] is True
    assert dados["simulated"] is True  # trial não é dado oficial
    assert "relatorio_pdf_base64" not in json.dumps(dados)

    pdf = http.get(f"/api/v1/ecac/fiscal-situation/{client.id}/relatorio")
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content == PDF_REGULAR


async def test_refresh_sem_procuracao_registra_aviso(client_with_auth_a, test_db, monkeypatch):
    http, _, client, _ = client_with_auth_a
    client.document = "12345678000190"
    await test_db.commit()
    monkeypatch.setattr(settings, "ECAC_PROVIDER", "integra_contador")
    monkeypatch.setattr(settings, "SERPRO_AMBIENTE", "trial")

    async def negado(self, cpf_cnpj):
        raise AutorizacaoAusente("sem procuração")

    monkeypatch.setattr(ic.IntegraContadorProvider, "fetch_fiscal_situation", negado)
    assert http.post(f"/api/v1/ecac/fiscal-situation/{client.id}/refresh").status_code == 200
    await run_pending(test_db)
    dados = http.get(f"/api/v1/ecac/fiscal-situation/{client.id}").json()
    assert dados["status_geral"] == "sem_autorizacao"
    assert dados["aviso"] == "sem procuração"
    assert dados["tem_relatorio"] is False
    assert http.get(f"/api/v1/ecac/fiscal-situation/{client.id}/relatorio").status_code == 404


async def test_refresh_cliente_sem_documento_responde_400(client_with_auth_a, test_db):
    http, _, client, _ = client_with_auth_a
    client.document = None
    await test_db.commit()
    assert http.post(f"/api/v1/ecac/fiscal-situation/{client.id}/refresh").status_code == 400


# ── ECAC-02: credenciais por escritório ─────────────────────────────────────

async def _cert(test_db, tenant_id, escopo="escritorio", client_id=None) -> uuid.UUID:
    cert_id = uuid.uuid4()
    test_db.add(CertificadoA1(
        id=cert_id, tenant_id=tenant_id, escopo=escopo, client_id=client_id,
        titular_nome="ESCRITORIO TESTE", documento=CNPJ_ESCRITORIO, tipo_documento="cnpj",
        emissor="AC Teste", numero_serie=str(cert_id.int)[:10], thumbprint_sha256=cert_id.hex * 2,
        valido_de=datetime.now(timezone.utc) - timedelta(days=1),
        valido_ate=datetime.now(timezone.utc) + timedelta(days=365),
        pfx_cifrado=cofre.cifrar(b"pfx", tenant_id=tenant_id, certificado_id=cert_id, campo="pfx"),
        senha_cifrada=cofre.cifrar(b"senha", tenant_id=tenant_id, certificado_id=cert_id, campo="senha"),
    ))
    await test_db.commit()
    return cert_id


def _corpo(cert_id, **extra):
    corpo = {
        "consumer_key": "chave-de-teste-abcd",
        "consumer_secret": "segredo-de-teste-wxyz",
        "certificado_id": str(cert_id),
        "contratante_cnpj": "11.222.333/0001-81",
        "autor_pedido_cnpj": CNPJ_ESCRITORIO,
    }
    corpo.update(extra)
    return corpo


async def test_credenciais_cifradas_e_nunca_devolvidas(client_with_auth_a, test_db, chave_cofre):
    http, user, _, _ = client_with_auth_a
    user.role = UserRole.OWNER
    await test_db.commit()
    cert_id = await _cert(test_db, user.tenant_id)

    assert http.get("/api/v1/ecac/serpro/credenciais").json()["configurado"] is False
    r = http.put("/api/v1/ecac/serpro/credenciais", json=_corpo(cert_id))
    assert r.status_code == 200, r.text
    resumo = r.json()
    assert resumo["configurado"] is True
    assert resumo["consumer_key_final"] == "abcd"
    assert resumo["contratante_cnpj"] == CNPJ_ESCRITORIO
    assert "chave-de-teste" not in r.text and "segredo-de-teste" not in r.text

    cred = (await test_db.execute(select(SerproCredencial))).scalar_one()
    assert b"chave-de-teste" not in cred.consumer_key_cifrada
    assert b"segredo-de-teste" not in cred.consumer_secret_cifrado
    assert cofre.decifrar(
        cred.consumer_secret_cifrado, tenant_id=user.tenant_id, certificado_id=cred.id,
        campo=serpro_credenciais.CAMPO_SECRET,
    ) == b"segredo-de-teste-wxyz"
    # Blob copiado para outro escritório não abre (dados associados).
    with pytest.raises(cofre.CertificadoIndisponivel):
        cofre.decifrar(cred.consumer_secret_cifrado, tenant_id=uuid.uuid4(), certificado_id=cred.id,
                       campo=serpro_credenciais.CAMPO_SECRET)

    # Troca sem chave/segredo mantém os atuais.
    r = http.put("/api/v1/ecac/serpro/credenciais", json=_corpo(cert_id, consumer_key="", consumer_secret=""))
    assert r.status_code == 200, r.text
    await test_db.refresh(cred)
    assert cofre.decifrar(
        cred.consumer_key_cifrada, tenant_id=user.tenant_id, certificado_id=cred.id,
        campo=serpro_credenciais.CAMPO_KEY,
    ) == b"chave-de-teste-abcd"

    assert http.delete("/api/v1/ecac/serpro/credenciais").status_code == 204
    assert http.get("/api/v1/ecac/serpro/credenciais").json()["configurado"] is False


async def test_credenciais_validacoes(client_with_auth_a, test_db, chave_cofre):
    http, user, client, _ = client_with_auth_a
    user.role = UserRole.OWNER
    await test_db.commit()
    cert_id = await _cert(test_db, user.tenant_id)
    cert_cliente = await _cert(test_db, user.tenant_id, escopo="cliente", client_id=client.id)

    sem_chave = http.put("/api/v1/ecac/serpro/credenciais", json=_corpo(cert_id, consumer_key=""))
    assert sem_chave.status_code == 400
    cnpj_ruim = http.put("/api/v1/ecac/serpro/credenciais", json=_corpo(cert_id, contratante_cnpj="11222333000100"))
    assert cnpj_ruim.status_code == 400
    assert http.put("/api/v1/ecac/serpro/credenciais", json=_corpo(cert_cliente)).status_code == 400
    assert http.put("/api/v1/ecac/serpro/credenciais", json=_corpo(uuid.uuid4())).status_code == 404


async def test_credenciais_so_para_gestor(client_with_auth_a, test_db, chave_cofre):
    http, user, _, _ = client_with_auth_a
    user.role = UserRole.MEMBER
    await test_db.commit()
    cert_id = await _cert(test_db, user.tenant_id)
    assert http.get("/api/v1/ecac/serpro/credenciais").status_code == 403
    assert http.put("/api/v1/ecac/serpro/credenciais", json=_corpo(cert_id)).status_code == 403
    assert http.delete("/api/v1/ecac/serpro/credenciais").status_code == 403


async def test_sem_chave_do_cofre_responde_503(client_with_auth_a, test_db, chave_cofre, monkeypatch):
    http, user, _, _ = client_with_auth_a
    user.role = UserRole.OWNER
    await test_db.commit()
    cert_id = await _cert(test_db, user.tenant_id)
    monkeypatch.setattr(settings, "CERT_ENCRYPTION_KEY", "", raising=False)
    assert http.put("/api/v1/ecac/serpro/credenciais", json=_corpo(cert_id)).status_code == 503
    assert (await test_db.execute(select(SerproCredencial))).scalars().all() == []


async def test_caixa_postal_trial_aparece_como_simulada(client_with_auth_a, monkeypatch):
    from app.domain.fiscal_mailbox.integrations.factory import build_fiscal_mailbox_provider

    http, user, _, db = client_with_auth_a
    monkeypatch.setattr(settings, "FISCAL_MAILBOX_PROVIDER", "serpro")
    monkeypatch.setattr(settings, "SERPRO_AMBIENTE", "trial")
    estado = http.get("/api/v1/fiscal-mailbox/provider-status").json()
    assert estado["simulated"] is True and estado["sync_available"] is True
    provider = await build_fiscal_mailbox_provider(db, user.tenant_id)
    assert provider.config.simulado
