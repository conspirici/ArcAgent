"""docs/gap_closure_plan.md Phase 5 #5: digest_service._label_alert's FR-O.4
is_urgent logic — CLIENT (tier-4/Expansion), LEAD (new_referral_stalled
only), EMAIL_DRAFT (never urgent) — per SDD §7.2 of
docs/orchestration_completion_plan.md."""
from backend.app.modules.notifications.digest import _label_alert
from backend.app.core.models import Alert, Client, EmailAccount, EmailDraft, EmailMessage, Lead


def test_client_tier_4_is_urgent(db_session):
    client = Client(email="c@example.com", company_name="Acme", current_step="Placement", tier=4)
    db_session.add(client)
    db_session.commit()

    result = _label_alert(Alert(entity_type="CLIENT", entity_id=client.id, alert_type="step_overdue"), db_session)

    assert result["is_urgent"] is True
    assert "Acme" in result["label"]


def test_client_expansion_step_is_urgent(db_session):
    client = Client(email="c2@example.com", company_name="Beta", current_step="Expansion", tier=2)
    db_session.add(client)
    db_session.commit()

    result = _label_alert(Alert(entity_type="CLIENT", entity_id=client.id, alert_type="step_overdue"), db_session)

    assert result["is_urgent"] is True


def test_client_neither_tier_nor_expansion_is_not_urgent(db_session):
    client = Client(email="c3@example.com", company_name="Gamma", current_step="Placement", tier=2)
    db_session.add(client)
    db_session.commit()

    result = _label_alert(Alert(entity_type="CLIENT", entity_id=client.id, alert_type="step_overdue"), db_session)

    assert result["is_urgent"] is False


def test_lead_new_referral_stalled_is_urgent(db_session):
    lead = Lead(email="l@example.com", company_name="Delta", pipeline_stage="New Referral")
    db_session.add(lead)
    db_session.commit()

    result = _label_alert(Alert(entity_type="LEAD", entity_id=lead.id, alert_type="new_referral_stalled"), db_session)

    assert result["is_urgent"] is True
    assert "Delta" in result["label"]


def test_lead_general_stall_is_not_urgent(db_session):
    lead = Lead(email="l2@example.com", company_name="Epsilon", pipeline_stage="Contacted")
    db_session.add(lead)
    db_session.commit()

    result = _label_alert(Alert(entity_type="LEAD", entity_id=lead.id, alert_type="lead_stalled"), db_session)

    assert result["is_urgent"] is False


def test_email_draft_alert_is_never_urgent(db_session):
    account = EmailAccount(email_address="ops@example.com")
    db_session.add(account)
    db_session.commit()

    message = EmailMessage(
        account_id=account.id, provider_message_id="m1", sender_email="lead@example.com",
        subject="Pricing question", message_hash="h1",
    )
    db_session.add(message)
    db_session.flush()

    draft = EmailDraft(message_id=message.id, subject="Re: Pricing question", status="PENDING")
    db_session.add(draft)
    db_session.commit()

    result = _label_alert(Alert(entity_type="EMAIL_DRAFT", entity_id=draft.id, alert_type="draft_stale"), db_session)

    assert result["is_urgent"] is False
    assert "Pricing question" in result["label"]
    assert "lead@example.com" in result["label"]
