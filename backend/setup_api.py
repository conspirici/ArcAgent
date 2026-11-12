import csv
import io
import datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from backend.db import get_session
from backend.models import Lead, Client, CrmEntity, Proposal, Meeting, Deliverable

router = APIRouter(prefix="/api/setup/contacts", tags=["setup"])

# Cross-contact views (all meetings / all deliverables) — distinct from
# `router` because those live under /api/setup/contacts/{id}/..., scoped to
# one contact; these are platform-wide lists with no single contact_id.
global_router = APIRouter(prefix="/api/setup", tags=["setup"])

VALID_CATEGORIES = {"LEAD", "CLIENT", "VENDOR", "INTERNAL"}

VALID_PIPELINE_STAGES = {
    "Referral/Sourcing", "New Referral", "Contacted", "Qualified",
    "Proposal Sent", "Negotiation", "Closed-Won", "Closed-Lost"
}

VALID_CURRENT_STEPS = {
    "Client Presentation", "Pre-Client Onboarding", "Reimbursement Strategy & Payment",
    "Infrastructure Setup", "Placement", "Marketing & Social Media Outreach",
    "Expansion", "Finished/Paused"
}


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


class ContactInput(BaseModel):
    category: str
    company_name: Optional[str] = None
    contact_name: Optional[str] = None
    email: str
    pipeline_stage: Optional[str] = None
    current_step: Optional[str] = None
    tier: Optional[int] = None
    source: Optional[str] = None
    owner: Optional[str] = None
    status: Optional[str] = "Active"
    date_entered_status: Optional[datetime.datetime] = None


class ContactPatch(BaseModel):
    company_name: Optional[str] = None
    contact_name: Optional[str] = None
    owner: Optional[str] = None


class StageUpdate(BaseModel):
    stage: str
    loss_reason: Optional[str] = None  # Required when stage = Closed-Lost (FR-3.8)


class StepUpdate(BaseModel):
    step: str
    pause_reason: Optional[str] = None  # Required when step = Finished/Paused (FR-3.14)


class ValidationResult(BaseModel):
    row: int
    is_valid: bool
    errors: List[str]
    data: Optional[dict] = None


class ImportRequest(BaseModel):
    contacts: List[ContactInput]


def validate_contact(data: dict, row_num: int) -> ValidationResult:
    errors = []
    category = data.get("category", "").upper()
    email = data.get("email", "").strip()

    if category not in VALID_CATEGORIES:
        errors.append(f"Row {row_num}: Invalid category '{category}'. Must be LEAD, CLIENT, VENDOR, or INTERNAL.")

    if not email:
        errors.append(f"Row {row_num}: Email is required.")

    if category == "LEAD":
        stage = data.get("pipeline_stage")
        if not stage:
            errors.append(f"Row {row_num}: pipeline_stage is required for LEAD.")
        elif stage not in VALID_PIPELINE_STAGES:
            errors.append(f"Row {row_num}: Invalid pipeline_stage '{stage}'.")

        # The daily team digest (digest_service.run_digest_delivery) sends to
        # Lead.owner as a literal email address — a plain name like "Sarah"
        # silently drops that lead out of every team digest forever with no
        # error anywhere. Catch it here instead of at digest time.
        owner = (data.get("owner") or "").strip()
        if owner and "@" not in owner:
            errors.append(f"Row {row_num}: owner must be a valid email address (e.g. sarah@company.com) — it's used to send the daily team digest.")

    if category == "CLIENT":
        step = data.get("current_step")
        if not step:
            errors.append(f"Row {row_num}: current_step is required for CLIENT.")
        elif step not in VALID_CURRENT_STEPS:
            errors.append(f"Row {row_num}: Invalid current_step '{step}'.")

        tier_str = data.get("tier")
        if tier_str:
            try:
                tier = int(tier_str)
                if tier not in [1, 2, 3, 4]:
                    errors.append(f"Row {row_num}: tier must be 1, 2, 3, or 4.")
            except ValueError:
                errors.append(f"Row {row_num}: tier must be a number.")

    return ValidationResult(
        row=row_num,
        is_valid=len(errors) == 0,
        errors=errors,
        data=data if len(errors) == 0 else None
    )


def insert_validated_contact(contact: ContactInput, db: Session):
    cat = contact.category.upper()
    if cat == "LEAD":
        obj = Lead(
            company_name=contact.company_name,
            contact_name=contact.contact_name,
            email=contact.email,
            pipeline_stage=contact.pipeline_stage,
            source=contact.source,
            owner=contact.owner,
            date_entered_status=contact.date_entered_status or _now()
        )
        db.add(obj)
    elif cat == "CLIENT":
        obj = Client(
            company_name=contact.company_name,
            contact_name=contact.contact_name,
            email=contact.email,
            current_step=contact.current_step,
            tier=contact.tier,
            status=contact.status or "Active",
            date_entered_status=contact.date_entered_status or _now()
        )
        db.add(obj)
    elif cat in ["VENDOR", "INTERNAL"]:
        is_domain = contact.email.startswith("@")
        obj = CrmEntity(
            kind=cat,
            name=contact.contact_name or contact.company_name,
            email=None if is_domain else contact.email,
            domain=contact.email.lstrip("@") if is_domain else None,
            status="ACTIVE"
        )
        db.add(obj)


@router.post("/validate", response_model=List[ValidationResult])
async def validate_csv(file: UploadFile = File(...)):
    content = await file.read()
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="Invalid CSV format. Must be UTF-8.")

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise HTTPException(status_code=400, detail="Empty CSV or missing headers.")

    results = []
    for i, row in enumerate(reader, start=2):
        results.append(validate_contact(row, i))

    return results


@router.post("/import")
def import_contacts(req: ImportRequest, db: Session = Depends(get_session)):
    for c in req.contacts:
        insert_validated_contact(c, db)
    db.commit()
    return {"status": "success", "imported": len(req.contacts)}


@router.post("")
def add_contact(contact: ContactInput, db: Session = Depends(get_session)):
    res = validate_contact(contact.model_dump(), 1)
    if not res.is_valid:
        raise HTTPException(status_code=400, detail=res.errors)

    insert_validated_contact(contact, db)
    db.commit()
    return {"status": "success"}


@router.get("")
def list_contacts(category: Optional[str] = None, search: Optional[str] = None, db: Session = Depends(get_session)):
    results = []

    if not category or category == "LEAD":
        q = db.query(Lead)
        if search:
            q = q.filter(Lead.email.ilike(f"%{search}%") | Lead.company_name.ilike(f"%{search}%"))
        for l in q.all():
            results.append({
                "id": f"L-{l.id}",
                "category": "LEAD",
                "email": l.email,
                "company_name": l.company_name,
                "contact_name": l.contact_name,
                "pipeline_stage": l.pipeline_stage,
                "source": l.source,
                "owner": l.owner,
                "date_entered_status": l.date_entered_status.isoformat() if l.date_entered_status else None,
                "product_type": l.product_type,
                "market": l.market,
                "message_intent": l.message_intent,
                "lead_classification": l.lead_classification,
                "briefing_card": l.briefing_card,
                "tier": l.tier,
                "tier_score": l.tier_score,
            })

    if not category or category == "CLIENT":
        q = db.query(Client)
        if search:
            q = q.filter(Client.email.ilike(f"%{search}%") | Client.company_name.ilike(f"%{search}%"))
        for c in q.all():
            results.append({
                "id": f"C-{c.id}",
                "category": "CLIENT",
                "email": c.email,
                "company_name": c.company_name,
                "contact_name": c.contact_name,
                "current_step": c.current_step,
                "tier": c.tier,
                "tier_score": c.tier_score,
                "status": c.status,
                "date_entered_status": c.date_entered_status.isoformat() if c.date_entered_status else None,
            })

    if not category or category in ["VENDOR", "INTERNAL"]:
        q = db.query(CrmEntity)
        if category:
            q = q.filter(CrmEntity.kind == category)
        else:
            q = q.filter(CrmEntity.kind.in_(["VENDOR", "INTERNAL"]))

        if search:
            q = q.filter(CrmEntity.email.ilike(f"%{search}%") | CrmEntity.domain.ilike(f"%{search}%"))

        for e in q.all():
            val = e.email if e.email else f"@{e.domain}"
            results.append({"id": f"E-{e.id}", "category": e.kind, "email": val, "company_name": e.name})

    return results


@router.patch("/{contact_id}/stage")
def update_stage(contact_id: str, body: StageUpdate, db: Session = Depends(get_session)):
    """Update a lead's pipeline stage. Closed-Won auto-converts to a client."""
    if not contact_id.startswith("L-"):
        raise HTTPException(status_code=400, detail="Stage updates only apply to Leads (L- prefix)")

    if body.stage not in VALID_PIPELINE_STAGES:
        raise HTTPException(status_code=400, detail=f"Invalid stage '{body.stage}'")

    # FR-3.8: Closed-Lost requires a reason
    if body.stage == "Closed-Lost" and not body.loss_reason:
        raise HTTPException(status_code=400, detail="A loss_reason is required when moving a lead to Closed-Lost.")

    lead_id = int(contact_id[2:])
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    lead.pipeline_stage = body.stage
    lead.date_entered_status = _now()

    # FR-3.8: Record loss reason and set 90-day reactivation reminder
    if body.stage == "Closed-Lost":
        lead.loss_reason = body.loss_reason
        lead.reactivation_due = _now() + datetime.timedelta(days=90)
    else:
        # Clear loss fields if re-opened
        lead.loss_reason = None
        lead.reactivation_due = None

    # SDD §4 `proposals` table (docs/gap_closure_plan.md Phase 2, Design
    # decision #4): mirrors the three stage transitions that already map
    # cleanly onto the table's columns. `proposal_number` is left null — no
    # FR defines a numbering scheme.
    if body.stage == "Proposal Sent":
        open_proposal = (
            db.query(Proposal)
            .filter(Proposal.lead_id == lead.id, Proposal.status == "SENT")
            .first()
        )
        if not open_proposal:
            db.add(Proposal(lead_id=lead.id, sent_at=_now(), status="SENT"))
    elif body.stage in ("Closed-Won", "Closed-Lost"):
        open_proposal = (
            db.query(Proposal)
            .filter(Proposal.lead_id == lead.id, Proposal.status == "SENT")
            .order_by(Proposal.sent_at.desc())
            .first()
        )
        if open_proposal:
            if body.stage == "Closed-Won":
                open_proposal.signed_at = _now()
                open_proposal.status = "SIGNED"
            else:
                open_proposal.status = "LOST"

    db.commit()
    db.refresh(lead)

    # Auto-convert to Client on Closed-Won (FR-3.7)
    if body.stage == "Closed-Won":
        existing = db.query(Client).filter(Client.email == lead.email).first()
        if not existing:
            new_client = Client(
                company_name=lead.company_name,
                contact_name=lead.contact_name,
                email=lead.email,
                current_step="Client Presentation",
                tier=1,
                tier_score=0,
                status="Active",
                date_entered_status=_now(),
                completed_steps=[],
            )
            db.add(new_client)
            db.commit()
            db.refresh(new_client)

    return {"status": "updated", "stage": body.stage}



@router.patch("/{contact_id}/step")
def update_step(contact_id: str, body: StepUpdate, db: Session = Depends(get_session)):
    """Update a client's process step."""
    if not contact_id.startswith("C-"):
        raise HTTPException(status_code=400, detail="Step updates only apply to Clients (C- prefix)")

    if body.step not in VALID_CURRENT_STEPS:
        raise HTTPException(status_code=400, detail=f"Invalid step '{body.step}'")

    client_id = int(contact_id[2:])
    client = db.query(Client).filter(Client.id == client_id).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")

    # FR-3.14: Finished/Paused requires a pause reason
    if body.step == "Finished/Paused" and not body.pause_reason:
        raise HTTPException(status_code=400, detail="A pause_reason is required when moving a client to Finished/Paused.")

    # FR-3.12: Expansion is gated — Steps 1–5 must be completed first
    STEPS_BEFORE_EXPANSION = [
        "Client Presentation",
        "Pre-Client Onboarding",
        "Reimbursement Strategy & Payment",
        "Infrastructure Setup",
        "Placement",
        "Marketing & Social Media Outreach",
    ]
    if body.step == "Expansion":
        completed = client.completed_steps or []
        missing = [s for s in STEPS_BEFORE_EXPANSION if s not in completed]
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot move to Expansion. The following steps must be completed first: {', '.join(missing)}"
            )

    # Mark the current step as completed before moving to the new one
    completed = list(client.completed_steps or [])
    if client.current_step and client.current_step not in completed:
        completed.append(client.current_step)
    client.completed_steps = completed

    # Apply new step
    client.current_step = body.step
    client.date_entered_status = _now()

    # FR-3.14: Record pause reason and set 60-day check-in
    if body.step == "Finished/Paused":
        client.pause_reason = body.pause_reason
        client.checkin_due = _now() + datetime.timedelta(days=60)
        client.status = "Paused"
    else:
        # Clear pause fields if reactivated
        client.pause_reason = None
        client.checkin_due = None
        client.status = "Active"

    db.commit()
    db.refresh(client)

    # Module 6 (FR-6.2): generate the deliverable for the step just entered.
    # generate_for_step never raises (internal try/except), but this call
    # site stays defended anyway so a Drive failure can never break the step
    # update response — it just leaves the row pending for the daily retry.
    try:
        from backend import deliverable_generator
        deliverable_generator.generate_for_step(client, body.step, db)
    except Exception as exc:
        import logging
        logging.getLogger(__name__).warning("Module 6: deliverable generation failed for client %s: %s", client.id, exc)

    return {"status": "updated", "step": body.step, "completed_steps": client.completed_steps}



@router.get("/{contact_id}/meetings")
def list_contact_meetings(contact_id: str, db: Session = Depends(get_session)):
    """Module 5 (FR-5.1-5.5), read-only: this entity's calendar meetings."""
    from backend.models import Meeting

    if contact_id.startswith("L-"):
        entity_type, entity_id = "LEAD", int(contact_id[2:])
    elif contact_id.startswith("C-"):
        entity_type, entity_id = "CLIENT", int(contact_id[2:])
    else:
        raise HTTPException(status_code=400, detail="Meetings are only available for Leads (L-) and Clients (C-)")

    meetings = (
        db.query(Meeting)
        .filter(Meeting.entity_type == entity_type, Meeting.entity_id == entity_id)
        .order_by(Meeting.starts_at.desc())
        .all()
    )
    return [
        {
            "id": m.id,
            "calendar_event_id": m.calendar_event_id,
            "starts_at": m.starts_at.isoformat() if m.starts_at else None,
            "ends_at": m.ends_at.isoformat() if m.ends_at else None,
            "brief_generated_at": m.brief_generated_at.isoformat() if m.brief_generated_at else None,
            "notes_processed_at": m.notes_processed_at.isoformat() if m.notes_processed_at else None,
        }
        for m in meetings
    ]


@router.get("/{contact_id}/proposals")
def list_contact_proposals(contact_id: str, db: Session = Depends(get_session)):
    """SDD §4, read-only: this lead's proposal history (docs/gap_closure_plan.md
    Phase 2). Unlike alerts/meetings, proposals aren't polymorphic — always a
    Lead (a proposal is sent during the Lead pipeline, before Closed-Won
    creates a Client row)."""
    if not contact_id.startswith("L-"):
        raise HTTPException(status_code=400, detail="Proposals are only available for Leads (L-)")
    lead_id = int(contact_id[2:])

    proposals = (
        db.query(Proposal)
        .filter(Proposal.lead_id == lead_id)
        .order_by(Proposal.sent_at.desc())
        .all()
    )
    return [
        {
            "id": p.id,
            "proposal_number": p.proposal_number,
            "sent_at": p.sent_at.isoformat() if p.sent_at else None,
            "signed_at": p.signed_at.isoformat() if p.signed_at else None,
            "status": p.status,
        }
        for p in proposals
    ]


@router.get("/{contact_id}/deliverables")
def list_contact_deliverables(contact_id: str, db: Session = Depends(get_session)):
    """Module 6 (FR-6.1-6.4), read-only: this client's generated deliverables.
    Unlike alerts/meetings, deliverables aren't polymorphic — always a Client."""
    from backend.models import Deliverable

    if not contact_id.startswith("C-"):
        raise HTTPException(status_code=400, detail="Deliverables are only available for Clients (C-)")
    client_id = int(contact_id[2:])

    deliverables = (
        db.query(Deliverable)
        .filter(Deliverable.client_id == client_id)
        .order_by(Deliverable.created_at.desc())
        .all()
    )
    return [
        {
            "id": d.id,
            "step": d.step,
            "generated_at": d.generated_at.isoformat() if d.generated_at else None,
            "drive_link": d.drive_link,
            "last_error": d.last_error,
        }
        for d in deliverables
    ]


@router.patch("/{contact_id}")
def update_contact(contact_id: str, body: ContactPatch, db: Session = Depends(get_session)):
    """General field edit for an existing Lead/Client — today this exists
    mainly to fix a Lead's `owner`, which can otherwise only be set at
    creation (manual add or CSV import) and, if entered as a name instead of
    an email, silently drops that lead out of every daily team digest with
    no visible error (see digest_service.run_digest_delivery)."""
    if contact_id.startswith("L-"):
        obj = db.query(Lead).filter(Lead.id == int(contact_id[2:])).first()
        is_lead = True
    elif contact_id.startswith("C-"):
        obj = db.query(Client).filter(Client.id == int(contact_id[2:])).first()
        is_lead = False
    else:
        raise HTTPException(status_code=400, detail="Only Leads (L-) and Clients (C-) can be edited")
    if not obj:
        raise HTTPException(status_code=404, detail="Contact not found")

    if body.owner is not None:
        if not is_lead:
            raise HTTPException(status_code=400, detail="owner only applies to Leads")
        owner = body.owner.strip()
        if owner and "@" not in owner:
            raise HTTPException(status_code=400, detail="owner must be a valid email address — it's used to send the daily team digest.")
        obj.owner = owner or None

    if body.company_name is not None:
        obj.company_name = body.company_name.strip() or None
    if body.contact_name is not None:
        obj.contact_name = body.contact_name.strip() or None

    db.commit()
    return {"status": "updated"}


@router.delete("/{contact_id}")
def delete_contact(contact_id: str, db: Session = Depends(get_session)):
    if contact_id.startswith("L-"):
        db.query(Lead).filter(Lead.id == int(contact_id[2:])).delete()
    elif contact_id.startswith("C-"):
        db.query(Client).filter(Client.id == int(contact_id[2:])).delete()
    elif contact_id.startswith("E-"):
        db.query(CrmEntity).filter(CrmEntity.id == int(contact_id[2:])).delete()
    else:
        raise HTTPException(status_code=400, detail="Invalid ID format")
    db.commit()
    return {"status": "deleted"}


# ---------------------------------------------------------------------------
# Cross-contact views — Module 5 (meetings) and Module 6 (deliverables) had
# no page anywhere that showed them outside a single contact's detail modal
# on /pipeline. These back the new /meetings and /deliverables pages.
# ---------------------------------------------------------------------------

@global_router.get("/meetings")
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


@global_router.get("/deliverables")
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


@global_router.post("/deliverables/{deliverable_id}/retry")
def retry_deliverable(deliverable_id: int, db: Session = Depends(get_session)):
    from backend import deliverable_generator

    result = deliverable_generator.retry_one(deliverable_id, db)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


class DeliverableChangeRequest(BaseModel):
    instructions: str


@global_router.post("/deliverables/{deliverable_id}/request-changes")
def request_deliverable_changes(deliverable_id: int, body: DeliverableChangeRequest, db: Session = Depends(get_session)):
    from backend import deliverable_generator

    result = deliverable_generator.request_deliverable_changes(deliverable_id, body.instructions, db)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@global_router.post("/deliverables/{deliverable_id}/approve")
def approve_deliverable(deliverable_id: int, db: Session = Depends(get_session)):
    from backend import deliverable_generator

    result = deliverable_generator.approve_and_send_deliverable(deliverable_id, db)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result
