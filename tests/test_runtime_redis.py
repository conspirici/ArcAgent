"""Phase 4: runtime state shared through Redis, and scrape routes enqueueing
Celery tasks instead of running in the API process."""
import pytest

from backend.app.core import runtime
from backend.app.core.redis_client import get_redis


def _redis_up() -> bool:
    try:
        return bool(get_redis().ping())
    except Exception:
        return False


needs_redis = pytest.mark.skipif(not _redis_up(), reason="Redis not reachable at REDIS_URL")


@pytest.fixture
def isolated_keys(monkeypatch):
    monkeypatch.setattr(runtime, "STATE_KEY", "arcagent:test:run_state")
    monkeypatch.setattr(runtime, "LOGS_KEY", "arcagent:test:logs")
    yield
    get_redis().delete("arcagent:test:run_state", "arcagent:test:logs")


@needs_redis
def test_state_round_trips_through_redis(isolated_keys):
    runtime.set_state(status="running", asset_id=7)
    runtime.set_state(phase="extracting")  # merges, doesn't replace
    state = runtime.get_state()
    assert (state["status"], state["asset_id"], state["phase"]) == ("running", 7, "extracting")
    assert state["updated_at"]


@needs_redis
def test_logs_are_capped_ring_buffer(isolated_keys, monkeypatch):
    monkeypatch.setattr(runtime, "_LOG_LIMIT", 3)
    for i in range(5):
        runtime.log(f"line {i}")
    assert [e["message"] for e in runtime.get_logs(10)] == ["line 2", "line 3", "line 4"]


def test_falls_back_when_redis_down(monkeypatch):
    def boom():
        raise ConnectionError("redis down")

    monkeypatch.setattr(runtime, "get_redis", boom)
    monkeypatch.setattr(runtime, "_local_logs", [])
    runtime.log("still logged")
    runtime.set_state(status="running")
    runtime.publish_event({"type": "noop"})  # must not raise
    assert runtime.get_logs()[-1]["message"] == "still logged"
    assert runtime.get_state()["status"] == "running"


@needs_redis
def test_oauth_state_is_single_use():
    from backend.app.modules.email import router as email_router

    email_router._save_oauth_state("test-state-xyz", "verifier-123")
    assert email_router._pop_oauth_state("test-state-xyz") == {"code_verifier": "verifier-123"}
    assert email_router._pop_oauth_state("test-state-xyz") is None  # replay rejected


def test_extract_route_enqueues_on_browser_queue(monkeypatch):
    from fastapi.testclient import TestClient

    from backend.app.core.auth import get_current_user
    from backend.app.main import app
    from backend.app.modules.intelligence import router as intel_router
    from backend.app.modules.intelligence import tasks

    sent = []
    monkeypatch.setattr(tasks.extract_asset, "delay", lambda *a: sent.append(a))
    monkeypatch.setattr(intel_router, "get_asset", lambda asset_id: {"id": asset_id, "url": "https://x.test"})
    monkeypatch.setattr(intel_router, "has_active_run", lambda asset_id: False)
    app.dependency_overrides[get_current_user] = lambda: {"email": "t@test"}
    try:
        response = TestClient(app).post("/api/assets/5/extract")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert sent == [(5, "extract")]
    route = tasks.extract_asset.app.amqp.router.route({}, tasks.extract_asset.name)
    assert route["queue"].name == "browser"


@needs_redis
def test_events_published_anywhere_reach_local_sockets(monkeypatch):
    """A worker's publish_event lands on this API process's WebSocket clients."""
    import asyncio

    monkeypatch.setattr(runtime, "EVENTS_CHANNEL", "arcagent:test:events")
    received = []

    class FakeSocket:
        async def accept(self):
            pass

        async def send_json(self, message):
            received.append(message)

    async def scenario():
        manager = runtime.IntelligenceWSManager()
        await manager.connect(FakeSocket())
        relay = asyncio.create_task(manager.relay_events())
        for _ in range(50):  # wait for the subscription to be live
            await asyncio.sleep(0.05)
            if get_redis().pubsub_numsub("arcagent:test:events")[0][1]:
                break
        await asyncio.to_thread(runtime.publish_event, {"type": "run_progress", "done": 3})
        for _ in range(50):
            if received:
                break
            await asyncio.sleep(0.05)
        relay.cancel()
        await asyncio.gather(relay, return_exceptions=True)

    asyncio.run(scenario())
    assert received == [{"type": "run_progress", "done": 3}]
