"""Module 5: platform-wide meetings list (backs /meetings)."""
import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.app.core.database import get_session
from backend.app.core.models import Client, Deliverable, Lead, Meeting

# Kept under /api/setup for frontend compatibility.
router = APIRouter(prefix="/api/setup", tags=["meetings"])


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


@router.get("/meetings")
def list_all_meetings(upcoming: Optional[bool] = None, db: Session = Depends(get_session)):
    q = db.query(Meeting)
    if upcoming:
        q = q.filter(Meeting.starts_at >= _now())
    meetings = q.order_by(Meeting.starts_at.desc()).all()

    lead_ids = {m.entity_id for m in meetings if m.entity_type == "LEAD"}
    client_ids = {m.entity_id for m in meetings if m.entity_type == "CLIENT"}
    leads = {l.id: l for l in db.query(Lead).filter(Lead.id.in_(lead_ids)).all()} if lead_ids else {}
    clients = {c.id: c for c in db.query(Client).filter(Client.id.in_(client_ids)).all()} if client_ids else {}

    results = []
    for m in meetings:
        entity = leads.get(m.entity_id) if m.entity_type == "LEAD" else clients.get(m.entity_id)
        results.append({
            "id": m.id,
            "contact_id": f"{'L' if m.entity_type == 'LEAD' else 'C'}-{m.entity_id}",
            "contact_label": (entity.company_name or entity.contact_name or entity.email) if entity else "Unknown contact",
            "entity_type": m.entity_type,
            "starts_at": m.starts_at.isoformat() if m.starts_at else None,
            "ends_at": m.ends_at.isoformat() if m.ends_at else None,
            "organizer_email": m.organizer_email,
            "brief_generated_at": m.brief_generated_at.isoformat() if m.brief_generated_at else None,
            "notes_processed_at": m.notes_processed_at.isoformat() if m.notes_processed_at else None,
        })
    return results
