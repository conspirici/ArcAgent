"""A Run whose process died mid-extraction must not lock its store forever."""
from datetime import datetime, timedelta, timezone

from backend.app.modules.intelligence import repository as db
from backend.app.core.models import Asset, Run


def _asset(db_session):
    asset = Asset(name="Stale Store", url="https://stale.test")
    db_session.add(asset)
    db_session.flush()
    return asset


def _run(db_session, asset_id, run_id, *, minutes_ago):
    beat = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    db_session.add(Run(id=run_id, asset_id=asset_id, kind="extract", status="running", started_at=beat, heartbeat_at=beat))
    db_session.flush()


def test_live_run_blocks_new_runs(db_session):
    asset = _asset(db_session)
    _run(db_session, asset.id, "live", minutes_ago=1)
    assert db.has_active_run(asset.id, session=db_session) is True
    assert db_session.get(Run, "live").status == "running"


def test_stale_run_is_failed_and_unblocks(db_session):
    asset = _asset(db_session)
    _run(db_session, asset.id, "dead", minutes_ago=db.settings.run_stale_minutes + 5)
    assert db.has_active_run(asset.id, session=db_session) is False
    run = db_session.get(Run, "dead")
    db_session.refresh(run)
    assert run.status == "failed"
    assert run.finished_at is not None


def test_heartbeat_keeps_long_run_alive(db_session):
    asset = _asset(db_session)
    _run(db_session, asset.id, "long", minutes_ago=db.settings.run_stale_minutes + 5)
    db.touch_run("long", session=db_session)
    assert db.has_active_run(asset.id, session=db_session) is True


def test_fail_stale_runs_scoped_to_asset(db_session):
    a, b = _asset(db_session), Asset(name="Other", url="https://other.test")
    db_session.add(b)
    db_session.flush()
    old = db.settings.run_stale_minutes + 5
    _run(db_session, a.id, "a-dead", minutes_ago=old)
    _run(db_session, b.id, "b-dead", minutes_ago=old)
    assert db.fail_stale_runs(a.id, session=db_session) == 1
    db_session.expire_all()
    assert db_session.get(Run, "b-dead").status == "running"
