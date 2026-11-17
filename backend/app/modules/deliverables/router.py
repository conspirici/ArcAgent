"""Module 6: deliverables list, retry, change requests and approval (backs /deliverables)."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.app.core.database import get_session
from backend.app.core.models import Client, Deliverable, Lead, Meeting

# Kept under /api/setup for frontend compatibility.
router = APIRouter(prefix="/api/setup", tags=["deliverables"])


@router.get("/deliverables")
def list_all_deliverables(status: Optional[str] = None, db: Session = Depends(get_session)):
    """status: 'pending' (generated_at IS NULL) | 'generated' | omitted for all."""
    q = db.query(Deliverable)
    if status == "pending":
        q = q.filter(Deliverable.generated_at.is_(None))
    elif status == "generated":
        q = q.filter(Deliverable.generated_at.isnot(None))
    deliverables = q.order_by(Deliverable.created_at.desc()).all()

    client_ids = {d.client_id for d in deliverables}
    clients = {c.id: c for c in db.query(Client).filter(Client.id.in_(client_ids)).all()} if client_ids else {}

    results = []
    for d in deliverables:
        client = clients.get(d.client_id)
        results.append({
            "id": d.id,
            "client_id": f"C-{d.client_id}",
            "client_label": (client.company_name or client.contact_name or client.email) if client else "Unknown client",
            "client_email": client.email if client else None,
            "step": d.step,
            "generated_at": d.generated_at.isoformat() if d.generated_at else None,
            "drive_link": d.drive_link,
            "last_error": d.last_error,
            "created_at": d.created_at.isoformat() if d.created_at else None,
            "email_subject": d.email_subject,
            "email_body": d.email_body,
            "client_doc_link": d.client_doc_link,
            "approved_at": d.approved_at.isoformat() if d.approved_at else None,
        })
    return results


@router.post("/deliverables/{deliverable_id}/retry")
def retry_deliverable(deliverable_id: int, db: Session = Depends(get_session)):
    from backend.app.modules.deliverables import generator as deliverable_generator

    result = deliverable_generator.retry_one(deliverable_id, db)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


class DeliverableChangeRequest(BaseModel):
    instructions: str


@router.post("/deliverables/{deliverable_id}/request-changes")
def request_deliverable_changes(deliverable_id: int, body: DeliverableChangeRequest, db: Session = Depends(get_session)):
    from backend.app.modules.deliverables import generator as deliverable_generator

    result = deliverable_generator.request_deliverable_changes(deliverable_id, body.instructions, db)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.post("/deliverables/{deliverable_id}/approve")
def approve_deliverable(deliverable_id: int, db: Session = Depends(get_session)):
    from backend.app.modules.deliverables import generator as deliverable_generator

    result = deliverable_generator.approve_and_send_deliverable(deliverable_id, db)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result
