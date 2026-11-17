"""docs/gap_closure_plan.md Phase 5 #4: module2_service.audit_stale_drafts's
rule-based SEND/HOLD/DELETE/REVIEW label table (Design decision #5 of
docs/orchestration_completion_plan.md) and its stale-only / resolve-on-clear
behavior. All ClickUp calls are mocked — no real HTTP is ever made.

Label text only ever leaves audit_stale_drafts via the ClickUp task name (the
Alert row itself has no label column), so the label-specific tests force
ClickUp "configured" and capture what would have been sent to _create_task;
the flagged-count/resolve tests instead force it "unconfigured" to exercise
the plain Alert-row path.
"""
from datetime import datetime, timedelta, timezone

import pytest

import backend.app.modules.pipeline.clickup as clickup_service
import backend.app.modules.email.service as module2_service
from backend.app.core.models import Alert, EmailAccount, EmailDraft, EmailMessage

NOW = datetime.now(timezone.utc)


@pytest.fixture
def unconfigured(monkeypatch):
    monkeypatch.setattr(module2_service.settings, "clickup_api_key", None)
    monkeypatch.setattr(module2_service.settings, "clickup_list_id", None)


@pytest.fixture
def captured_tasks(monkeypatch):
    monkeypatch.setattr(module2_service.settings, "clickup_api_key", "fake-key")
    monkeypatch.setattr(module2_service.settings, "clickup_list_id", "fake-list")
    monkeypatch.setattr(clickup_service, "_fetch_open_tasks", lambda *a, **k: set())

    calls = []

    def _fake_create_task(list_id, api_key, name, description, priority=2):
        calls.append({"name": name, "description": description, "priority": priority})
        return f"fake-task-{len(calls)}"

    monkeypatch.setattr(clickup_service, "_create_task", _fake_create_task)
    return calls


def _make_account(db_session):
    account = EmailAccount(email_address="ops@example.com")
    db_session.add(account)
    db_session.commit()
    db_session.refresh(account)
    return account


def _make_stale_draft(db_session, account, *, category=None, confidence=None, hours_stale=72):
    message = EmailMessage(
        account_id=account.id,
        provider_message_id=f"msg-{category}-{confidence}-{hours_stale}",
        sender_email="lead@example.com",
        subject="Following up",
        message_hash=f"hash-{category}-{confidence}-{hours_stale}",
        category=category,
        confidence=confidence,
    )
    db_session.add(message)
    db_session.flush()

    draft = EmailDraft(
        message_id=message.id,
        subject="Re: Following up",
        body_text="...",
        status="PENDING",
        updated_at=NOW - timedelta(hours=hours_stale),
    )
    db_session.add(draft)
    db_session.commit()
    db_session.refresh(draft)
    return draft


@pytest.mark.parametrize(
    "category,confidence,expected_label",
    [
        ("NOISE", 0.9, "[DELETE]"),
        ("VENDOR", 0.9, "[DELETE]"),
        ("LEAD_REPLY", 0.9, "[SEND]"),
        ("LEAD_REPLY", 0.2, "[REVIEW]"),
        ("LEAD_REPLY", None, "[REVIEW]"),
        ("LEAD_REPLY", 0.65, "[HOLD]"),
    ],
)
def test_label_rule_table(db_session, captured_tasks, category, confidence, expected_label):
    account = _make_account(db_session)
    _make_stale_draft(db_session, account, category=category, confidence=confidence)

    result = module2_service.audit_stale_drafts(db_session)

    assert result["drafts_flagged"] == 1
    assert len(captured_tasks) == 1
    assert captured_tasks[0]["name"].startswith(expected_label)


def test_fresh_pending_draft_is_not_flagged(db_session, unconfigured):
    account = _make_account(db_session)
    _make_stale_draft(db_session, account, category="LEAD_REPLY", confidence=0.65, hours_stale=1)

    result = module2_service.audit_stale_drafts(db_session)

    assert result["drafts_flagged"] == 0
    assert db_session.query(Alert).count() == 0


def test_second_run_does_not_duplicate_the_open_alert(db_session, unconfigured):
    account = _make_account(db_session)
    _make_stale_draft(db_session, account, category="LEAD_REPLY", confidence=0.65)

    module2_service.audit_stale_drafts(db_session)
    result = module2_service.audit_stale_drafts(db_session)

    assert result["drafts_flagged"] == 0
    assert db_session.query(Alert).filter(Alert.alert_type == "draft_stale").count() == 1


def test_draft_approved_resolves_its_open_alert(db_session, unconfigured):
    account = _make_account(db_session)
    draft = _make_stale_draft(db_session, account, category="LEAD_REPLY", confidence=0.65)

    module2_service.audit_stale_drafts(db_session)
    draft.status = "APPROVED"
    db_session.commit()

    result = module2_service.audit_stale_drafts(db_session)

    assert result["alerts_resolved"] == 1
    alert = db_session.query(Alert).filter(Alert.entity_type == "EMAIL_DRAFT", Alert.entity_id == draft.id).one()
    assert alert.resolved_at is not None
