"""docs/gap_closure_plan.md Phase 2: update_stage writes/updates a Proposal
row on the three stage transitions that map onto its columns. setup_api's
route functions are plain callables (FastAPI's decorator returns them
unmodified), so this calls update_stage directly against the in-memory
session rather than spinning up the app."""
import pytest

from backend.app.core.models import Lead, Proposal
from backend.app.modules.pipeline.router import StageUpdate, update_stage


def _make_lead(db_session, stage="Qualified"):
    lead = Lead(email="lead@example.com", pipeline_stage=stage)
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)
    return lead


def test_proposal_sent_creates_a_proposal_row(db_session):
    lead = _make_lead(db_session)

    update_stage(f"L-{lead.id}", StageUpdate(stage="Proposal Sent"), db_session)

    proposal = db_session.query(Proposal).filter(Proposal.lead_id == lead.id).one()
    assert proposal.status == "SENT"
    assert proposal.sent_at is not None
    assert proposal.signed_at is None


def test_proposal_sent_twice_does_not_duplicate(db_session):
    lead = _make_lead(db_session)

    update_stage(f"L-{lead.id}", StageUpdate(stage="Proposal Sent"), db_session)
    update_stage(f"L-{lead.id}", StageUpdate(stage="Negotiation"), db_session)
    update_stage(f"L-{lead.id}", StageUpdate(stage="Proposal Sent"), db_session)

    assert db_session.query(Proposal).filter(Proposal.lead_id == lead.id).count() == 1


def test_closed_won_signs_the_open_proposal(db_session):
    lead = _make_lead(db_session, stage="Proposal Sent")
    update_stage(f"L-{lead.id}", StageUpdate(stage="Proposal Sent"), db_session)

    update_stage(f"L-{lead.id}", StageUpdate(stage="Closed-Won"), db_session)

    proposal = db_session.query(Proposal).filter(Proposal.lead_id == lead.id).one()
    assert proposal.status == "SIGNED"
    assert proposal.signed_at is not None


def test_closed_lost_marks_the_open_proposal_lost(db_session):
    lead = _make_lead(db_session, stage="Proposal Sent")
    update_stage(f"L-{lead.id}", StageUpdate(stage="Proposal Sent"), db_session)

    update_stage(f"L-{lead.id}", StageUpdate(stage="Closed-Lost", loss_reason="Went silent"), db_session)

    proposal = db_session.query(Proposal).filter(Proposal.lead_id == lead.id).one()
    assert proposal.status == "LOST"
    assert proposal.signed_at is None


def test_closed_won_without_a_proposal_does_not_error(db_session):
    lead = _make_lead(db_session, stage="Negotiation")

    update_stage(f"L-{lead.id}", StageUpdate(stage="Closed-Won"), db_session)

    assert db_session.query(Proposal).filter(Proposal.lead_id == lead.id).count() == 0
