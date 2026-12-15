"""Portal do cliente: como um documento entra em análise e sai dela.

O cliente manda o arquivo de um pedido do checklist: o pedido vira "received"
e o arquivo entra como documento "review" ligado ao pedido. O escritório
confere (documento "available" ↔ pedido "approved") ou pede reenvio com
motivo (documento "missing" ↔ pedido "rejected"); nos dois sentidos, e o
portal mostra um item só. O Foco lista o que chegou para conferir.
"""

import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.core.security import create_access_token, get_password_hash
from app.models.obligation import DocumentChecklistItem
from app.models.operations import ClientDocument
from app.models.user import User, UserRole

pytestmark = pytest.mark.integration


@pytest.fixture
async def cenario(test_db, tenant_a, user_a, client_a):
    from app.core.deps import get_db
    from app.main import app

    cliente = User(
        id=uuid.uuid4(), email="cliente.analise@example.com",
        hashed_password=get_password_hash("password123"), full_name="Cliente",
        tenant_id=tenant_a.id, role=UserRole.CLIENT, is_active=True,
    )
    test_db.add(cliente)
    client_a.portal_user_id = cliente.id
    pedido = DocumentChecklistItem(
        id=uuid.uuid4(), tenant_id=tenant_a.id, client_id=client_a.id,
        competence_month=date(2026, 11, 1), document_name="Extrato bancário", status="pending",
    )
    test_db.add(pedido)
    await test_db.commit()

    app.dependency_overrides[get_db] = lambda: test_db

    def http_de(user):
        h = TestClient(app)
        token = create_access_token(user_id=str(user.id), tenant_id=str(tenant_a.id), role=user.role.value)
        h.headers.update({"Authorization": f"Bearer {token}", "X-Tenant-ID": str(tenant_a.id)})
        return h

    yield http_de(cliente), http_de(user_a), pedido
    app.dependency_overrides.clear()


def _enviar(portal, pedido, nome="extrato.pdf"):
    resp = portal.post(
        "/api/v1/portal/my-documents",
        files={"file": (nome, b"%PDF-1.4 teste", "application/pdf")},
        data={"request_id": str(pedido.id), "kind": "checklist"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def test_pedir_reenvio_volta_o_pedido_ao_cliente_com_motivo(cenario, test_db):
    portal, escritorio, pedido = cenario
    doc_id = _enviar(portal, pedido)

    doc = await test_db.get(ClientDocument, uuid.UUID(doc_id))
    assert doc.checklist_item_id == pedido.id
    assert doc.status == "review"

    resp = escritorio.patch(f"/api/v1/documents/{doc_id}", json={"status": "missing", "notes": "Extrato ilegível"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["notes"] == "Pedido de reenvio: Extrato ilegível"

    await test_db.refresh(pedido)
    assert pedido.status == "rejected"
    assert pedido.notes == "Pedido de reenvio: Extrato ilegível"

    # Um item só no portal: o pedido, com o motivo e o botão de enviar.
    docs = portal.get("/api/v1/portal/my-overview").json()["documents"]
    assert [d["id"] for d in docs] == [str(pedido.id)]
    assert docs[0]["can_upload"] is True
    assert docs[0]["notes"] == "Pedido de reenvio: Extrato ilegível"

    # Reenvio substitui o arquivo no MESMO documento e o pedido volta a "received".
    assert _enviar(portal, pedido, "extrato-novo.pdf") == doc_id
    await test_db.refresh(pedido)
    await test_db.refresh(doc)
    assert pedido.status == "received"
    assert pedido.notes is None
    assert doc.status == "review"
    assert doc.notes == "Enviado pelo cliente no portal (extrato-novo.pdf)"


async def test_conferir_documento_aprova_o_pedido(cenario, test_db):
    portal, escritorio, pedido = cenario
    doc_id = _enviar(portal, pedido)
    resp = escritorio.patch(f"/api/v1/documents/{doc_id}", json={"status": "available"})
    assert resp.status_code == 200, resp.text
    await test_db.refresh(pedido)
    assert pedido.status == "approved"

    docs = portal.get("/api/v1/portal/my-overview").json()["documents"]
    assert [(d["id"], d["status"], d["can_upload"]) for d in docs] == [(doc_id, "available", False)]


async def test_decidir_pelo_checklist_vale_para_o_documento(cenario, test_db):
    portal, escritorio, pedido = cenario
    doc_id = _enviar(portal, pedido)

    resp = escritorio.patch(
        f"/api/v1/obligations/checklist/{pedido.id}", json={"status": "rejected", "notes": "Falta a página 2"},
    )
    assert resp.status_code == 200, resp.text
    doc = await test_db.get(ClientDocument, uuid.UUID(doc_id))
    await test_db.refresh(doc)
    assert doc.status == "missing"
    assert doc.notes == "Pedido de reenvio: Falta a página 2"

    _enviar(portal, pedido)
    resp = escritorio.patch(f"/api/v1/obligations/checklist/{pedido.id}", json={"status": "approved"})
    assert resp.status_code == 200, resp.text
    await test_db.refresh(doc)
    assert doc.status == "available"


async def test_nome_do_arquivo_sem_pastas(cenario, test_db):
    portal, _, _ = cenario
    resp = portal.post(
        "/api/v1/portal/my-documents",
        files={"file": ("../../etc/passwd.pdf", b"%PDF-1.4", "application/pdf")},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["name"] == "passwd.pdf"


async def test_foco_mostra_documento_recebido_para_conferir(cenario, test_db):
    portal, escritorio, pedido = cenario
    _enviar(portal, pedido)
    itens = escritorio.get("/api/v1/focus").json()["items"]
    docs = [i for i in itens if i["type"] == "document"]
    assert any(
        i["status"] == "review" and i["title"].startswith("Conferir documento recebido")
        and i["primary_action"]["href"] == "/documentos?status=review"
        for i in docs
    ), docs
