"""docs/gap_closure_plan.md Phase 1 + Phase 5 #2: advance_stage_from_activity
only promotes New Referral -> Contacted on a genuine post-entry reply
signal, and never touches any other stage."""
from datetime import datetime, timedelta, timezone

from backend.app.core.models import Lead
from backend.app.modules.pipeline.clickup import advance_stage_from_activity

NOW = datetime.now(timezone.utc)


def _make_lead(db_session, **overrides):
    defaults = dict(
        email=f"lead-{id(overrides)}@example.com",
        pipeline_stage="New Referral",
        date_entered_status=NOW - timedelta(days=2),
        last_activity_at=None,
    )
    defaults.update(overrides)
    lead = Lead(**defaults)
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)
    return lead


def test_advances_on_reply_after_stage_entry(db_session):
    lead = _make_lead(
        db_session,
        email="replied@example.com",
        date_entered_status=NOW - timedelta(days=2),
        last_activity_at=NOW - timedelta(hours=1),
    )

    result = advance_stage_from_activity(db_session)

    db_session.refresh(lead)
    assert lead.pipeline_stage == "Contacted"
    assert lead.date_entered_status == lead.last_activity_at
    assert result == {"leads_advanced": 1}


def test_no_activity_stays_new_referral(db_session):
    lead = _make_lead(db_session, email="silent@example.com", last_activity_at=None)

    result = advance_stage_from_activity(db_session)

    db_session.refresh(lead)
    assert lead.pipeline_stage == "New Referral"
    assert result == {"leads_advanced": 0}


def test_stale_activity_before_stage_entry_does_not_advance(db_session):
    # Activity recorded before the lead entered New Referral (e.g. carried
    # over from a prior stage) is not a fresh reply signal.
    lead = _make_lead(
        db_session,
        email="stale@example.com",
        date_entered_status=NOW - timedelta(days=1),
        last_activity_at=NOW - timedelta(days=5),
    )

    advance_stage_from_activity(db_session)

    db_session.refresh(lead)
    assert lead.pipeline_stage == "New Referral"


def test_other_stages_are_untouched(db_session):
    lead = _make_lead(
        db_session,
        email="negotiating@example.com",
        pipeline_stage="Negotiation",
        date_entered_status=NOW - timedelta(days=2),
        last_activity_at=NOW - timedelta(hours=1),
    )

    advance_stage_from_activity(db_session)

    db_session.refresh(lead)
    assert lead.pipeline_stage == "Negotiation"
