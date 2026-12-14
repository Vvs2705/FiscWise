"""SEC-B12: sessões de segundo plano definem o escritório antes de consultar.

A emissão de NFS-e e a consulta do e-CAC rodam fora da requisição, numa
sessão nova. Sem app.current_tenant_id, as policies com "OR tenant IS NULL"
deixam a sessão ver todos os escritórios; o filtro por tenant_id no código
vira a única barreira. Aqui a sessão nasce com o escritório definido.
"""

from __future__ import annotations

import uuid

import pytest

from app.api.v1.endpoints import ecac as ecac_ep
from app.api.v1.endpoints import invoices as invoices_ep


class _SessaoFalsa:
    def __init__(self, ordem: list):
        self.ordem = ordem
        self.info: dict = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def rollback(self):
        pass


def _preparar(monkeypatch, modulo, ordem):
    sessao = _SessaoFalsa(ordem)
    monkeypatch.setattr(modulo, "get_sessionmaker", lambda: (lambda: sessao))

    async def definir(db, tenant_id):
        ordem.append(("tenant", db, tenant_id))

    monkeypatch.setattr(modulo, "_set_current_tenant_context", definir, raising=False)
    return sessao


@pytest.mark.asyncio
async def test_emissao_nfse_define_escritorio(monkeypatch):
    ordem: list = []
    sessao = _preparar(monkeypatch, invoices_ep, ordem)
    tenant_id, invoice_id = uuid.uuid4(), uuid.uuid4()

    monkeypatch.setattr(invoices_ep, "build_nfse_provider", lambda: object())

    async def emitir(self, inv_id, ten_id, provider):
        ordem.append(("emitir", inv_id, ten_id))

    monkeypatch.setattr(invoices_ep.InvoiceService, "process_emission_sync", emitir)

    await invoices_ep.process_emission_background(invoice_id, tenant_id)

    assert ordem[0] == ("tenant", sessao, tenant_id)
    assert ordem[1] == ("emitir", invoice_id, tenant_id)


@pytest.mark.asyncio
async def test_consulta_ecac_define_escritorio(monkeypatch):
    ordem: list = []
    sessao = _preparar(monkeypatch, ecac_ep, ordem)
    tenant_id, client_id = uuid.uuid4(), uuid.uuid4()

    monkeypatch.setattr(ecac_ep, "build_ecac_provider", lambda: object())

    async def consultar(self, cli_id, ten_id, provider):
        ordem.append(("consultar", cli_id, ten_id))

    monkeypatch.setattr(ecac_ep.EcacService, "refresh_fiscal_situation_sync", consultar)

    await ecac_ep.refresh_fiscal_situation_background(client_id, tenant_id)

    assert ordem[0] == ("tenant", sessao, tenant_id)
    assert ordem[1] == ("consultar", client_id, tenant_id)
