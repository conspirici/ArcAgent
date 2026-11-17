"""docs/gap_closure_plan.md Phase 5 #3: clickup_service's alert dedup
semantics (FR-3.16 / SDD §4 audit trail) — condition-met-first-time creates
one Alert row, condition-met-again is a no-op, condition-clears resolves it.
_create_task is monkeypatched so no real ClickUp HTTP call is ever made."""
import backend.app.modules.pipeline.clickup as clickup_service
from backend.app.core.models import Alert


def _sync(db_session, existing, *, condition_met, entity_id=1):
    return clickup_service._sync_alert(
        db_session, existing,
        entity_type="LEAD", entity_id=entity_id, alert_type="lead_stalled",
        condition_met=condition_met,
        list_id="fake-list", api_key="fake-key",
        name="[STALLED] Lead: Acme", description="stalled", priority=2,
    )


def test_first_fire_creates_one_alert(db_session, monkeypatch):
    monkeypatch.setattr(clickup_service, "_create_task", lambda *a, **k: "clickup-task-1")

    created, resolved = _sync(db_session, existing=set(), condition_met=True)

    assert (created, resolved) == (1, 0)
    rows = db_session.query(Alert).all()
    assert len(rows) == 1
    assert rows[0].resolved_at is None
    assert rows[0].clickup_task_id == "clickup-task-1"


def test_second_fire_while_still_open_is_a_noop(db_session, monkeypatch):
    monkeypatch.setattr(clickup_service, "_create_task", lambda *a, **k: "clickup-task-1")

    _sync(db_session, existing=set(), condition_met=True)
    created, resolved = _sync(db_session, existing=set(), condition_met=True)

    assert (created, resolved) == (0, 0)
    assert db_session.query(Alert).count() == 1


def test_condition_clearing_resolves_the_open_alert(db_session, monkeypatch):
    monkeypatch.setattr(clickup_service, "_create_task", lambda *a, **k: "clickup-task-1")

    _sync(db_session, existing=set(), condition_met=True)
    created, resolved = _sync(db_session, existing=set(), condition_met=False)

    assert (created, resolved) == (0, 1)
    row = db_session.query(Alert).one()
    assert row.resolved_at is not None


def test_condition_never_met_is_a_noop(db_session, monkeypatch):
    monkeypatch.setattr(clickup_service, "_create_task", lambda *a, **k: "clickup-task-1")

    created, resolved = _sync(db_session, existing=set(), condition_met=False)

    assert (created, resolved) == (0, 0)
    assert db_session.query(Alert).count() == 0


def test_matching_open_clickup_task_name_records_alert_without_creating_task(db_session, monkeypatch):
    def _fail_if_called(*a, **k):
        raise AssertionError("_create_task should not be called when the name already has an open ClickUp task")

    monkeypatch.setattr(clickup_service, "_create_task", _fail_if_called)

    created, resolved = _sync(db_session, existing={"[STALLED] Lead: Acme"}, condition_met=True)

    assert (created, resolved) == (0, 0)
    assert db_session.query(Alert).count() == 1


def test_resolve_open_alert_returns_zero_when_none_open(db_session):
    assert clickup_service._resolve_open_alert(db_session, "LEAD", 999, "lead_stalled") == 0
