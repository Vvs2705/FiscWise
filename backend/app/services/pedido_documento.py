"""Documento do portal e pedido do checklist andam juntos.

O cliente manda o arquivo de um pedido do checklist pelo portal: o pedido vira
"received" e o arquivo entra como documento "review" ligado ao pedido
(client_documents.checklist_item_id). A partir daí a conferência do escritório,
feita em qualquer uma das duas telas, vale para as duas:

- documento "available" (Conferido)       ↔ pedido "approved";
- documento "missing" (Pedir reenvio)     ↔ pedido "rejected", com o motivo;
- documento "review" (arquivo novo)       ↔ pedido "received".
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

PREFIXO_REENVIO = "Pedido de reenvio: "

_DOC_PARA_PEDIDO = {"available": "approved", "missing": "rejected", "review": "received"}
_PEDIDO_PARA_DOC = {"approved": "available", "rejected": "missing"}


def nota_de_reenvio(motivo: Optional[str]) -> Optional[str]:
    """Motivo da recusa como o cliente lê no portal."""
    motivo = (motivo or "").strip()
    if not motivo:
        return None
    return motivo if motivo.startswith(PREFIXO_REENVIO) else f"{PREFIXO_REENVIO}{motivo}"


async def sincronizar_pedido(db: AsyncSession, documento) -> None:
    """Depois de mudar o status de um documento ligado, ajusta o pedido (sem commit)."""
    from app.models.obligation import DocumentChecklistItem

    if documento.checklist_item_id is None:
        return
    novo = _DOC_PARA_PEDIDO.get(documento.status)
    if novo is None:
        return
    pedido = (
        await db.execute(
            select(DocumentChecklistItem).where(
                and_(
                    DocumentChecklistItem.id == documento.checklist_item_id,
                    DocumentChecklistItem.tenant_id == documento.tenant_id,
                )
            )
        )
    ).scalar_one_or_none()
    if pedido is None or pedido.status == novo:
        return
    pedido.status = novo
    if novo == "rejected":
        pedido.notes = documento.notes
    if novo == "received" and pedido.received_at is None:
        pedido.received_at = datetime.now(timezone.utc)
    db.add(pedido)


async def sincronizar_documentos(db: AsyncSession, pedido) -> None:
    """Depois de aprovar ou recusar um pedido, ajusta o documento ligado (sem commit)."""
    from app.models.operations import ClientDocument

    novo = _PEDIDO_PARA_DOC.get(pedido.status)
    if novo is None:
        return
    documentos = (
        await db.execute(
            select(ClientDocument).where(
                and_(
                    ClientDocument.checklist_item_id == pedido.id,
                    ClientDocument.tenant_id == pedido.tenant_id,
                )
            )
        )
    ).scalars().all()
    for doc in documentos:
        if doc.status == novo:
            continue
        doc.status = novo
        if novo == "missing":
            doc.notes = nota_de_reenvio(pedido.notes) or doc.notes
        db.add(doc)
