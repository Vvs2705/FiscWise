"""SEC-B13: IDs vindos do corpo da requisição são conferidos contra o escritório.

- create_issuer (NFS-e): client_id de outro escritório era gravado no emissor.
- obrigações: assigned_to aceitava qualquer UUID (usuário de outro escritório),
  rule_id inexistente virava erro 500 e obligation_id do checklist podia
  apontar para obrigação de outro escritório.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException

from app.domain.invoices.repository import InvoiceRepository
from app.domain.invoices.schemas import InvoiceIssuerCreate
from app.domain.invoices.service import InvoiceService

AVULSA = {
    "competence_month": "2026-09-01",
    "due_date": "2026-10-20",
    "priority": "medium",
    "custom_name": "Alvará anual",
}


# ── NFS-e: emissor ───────────────────────────────────────────────────────────

async def test_emissor_com_cliente_de_outro_escritorio_404(test_db, tenant_a, client_b):
    service = InvoiceService(InvoiceRepository(test_db))
    payload = InvoiceIssuerCreate(
        cnpj="09134865000180", regime_tributario="simples",
        municipio_ibge="3550308", client_id=client_b.id,
    )
    with pytest.raises(HTTPException) as exc:
        await service.create_issuer(payload, tenant_a.id)
    assert exc.value.status_code == 404


async def test_emissor_com_cliente_do_proprio_escritorio_ok(test_db, tenant_a, client_a):
    service = InvoiceService(InvoiceRepository(test_db))
    payload = InvoiceIssuerCreate(
        cnpj="09134865000180", regime_tributario="simples",
        municipio_ibge="3550308", client_id=client_a.id,
    )
    issuer = await service.create_issuer(payload, tenant_a.id)
    assert issuer.client_id == client_a.id


# ── Obrigações ───────────────────────────────────────────────────────────────

def test_criar_obrigacao_responsavel_de_outro_escritorio_404(client_with_auth_a, user_b):
    http, _, client_a, _ = client_with_auth_a
    r = http.post("/api/v1/obligations/instances", json={
        **AVULSA, "client_id": str(client_a.id), "assigned_to": str(user_b.id),
    })
    assert r.status_code == 404, r.text


def test_criar_obrigacao_responsavel_do_proprio_escritorio_ok(client_with_auth_a):
    http, user_a, client_a, _ = client_with_auth_a
    r = http.post("/api/v1/obligations/instances", json={
        **AVULSA, "client_id": str(client_a.id), "assigned_to": str(user_a.id),
    })
    assert r.status_code == 201, r.text
    assert r.json()["assigned_to"] == str(user_a.id)


def test_criar_obrigacao_regra_inexistente_404(client_with_auth_a):
    http, _, client_a, _ = client_with_auth_a
    r = http.post("/api/v1/obligations/instances", json={
        **AVULSA, "client_id": str(client_a.id), "rule_id": str(uuid.uuid4()),
    })
    assert r.status_code == 404, r.text


def test_atualizar_responsavel_de_outro_escritorio_404(client_with_auth_a, user_b):
    http, _, client_a, _ = client_with_auth_a
    criado = http.post("/api/v1/obligations/instances", json={
        **AVULSA, "client_id": str(client_a.id),
    })
    assert criado.status_code == 201, criado.text
    r = http.patch(
        f"/api/v1/obligations/instances/{criado.json()['id']}",
        json={"assigned_to": str(user_b.id)},
    )
    assert r.status_code == 404, r.text


def test_checklist_com_obrigacao_inexistente_ou_alheia_404(client_with_auth_a):
    http, _, client_a, _ = client_with_auth_a
    r = http.post("/api/v1/obligations/checklist", json={
        "client_id": str(client_a.id),
        "obligation_id": str(uuid.uuid4()),
        "competence_month": "2026-09-01",
        "document_name": "Extrato bancário",
    })
    assert r.status_code == 404, r.text


def test_checklist_com_obrigacao_do_proprio_cliente_ok(client_with_auth_a):
    http, _, client_a, _ = client_with_auth_a
    criado = http.post("/api/v1/obligations/instances", json={
        **AVULSA, "client_id": str(client_a.id),
    })
    r = http.post("/api/v1/obligations/checklist", json={
        "client_id": str(client_a.id),
        "obligation_id": criado.json()["id"],
        "competence_month": "2026-09-01",
        "document_name": "Extrato bancário",
    })
    assert r.status_code == 201, r.text
