"""Per-process fallback of the global Groq per-minute limiter."""
from backend.app.core import llm_rate_limit as rl


def test_local_window_admits_up_to_limit(monkeypatch):
    monkeypatch.setattr(rl, "_local_calls", rl.deque())
    assert all(rl._try_local(3) == 0 for _ in range(3))
    wait = rl._try_local(3)
    assert 0 < wait <= 60


def test_falls_back_to_local_when_redis_down(monkeypatch):
    monkeypatch.setattr(rl, "_local_calls", rl.deque())
    monkeypatch.setattr(rl, "_get_redis", lambda: None)
    monkeypatch.setattr(rl.settings, "groq_max_calls_per_minute", 2)
    slept = []
    monkeypatch.setattr(rl.time, "sleep", lambda s: slept.append(s))
    rl.acquire_groq_slot()
    rl.acquire_groq_slot()
    assert slept == []


def test_disabled_when_limit_zero(monkeypatch):
    monkeypatch.setattr(rl.settings, "groq_max_calls_per_minute", 0)
    monkeypatch.setattr(rl, "_try_redis", lambda limit: (_ for _ in ()).throw(AssertionError("should not run")))
    rl.acquire_groq_slot()
