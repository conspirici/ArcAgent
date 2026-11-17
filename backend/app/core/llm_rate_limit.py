"""Global per-minute cap on Groq API calls (GROQ_MAX_CALLS_PER_MINUTE).

Every Groq call in the codebase (Module 1 extraction, Module 2 triage and
drafting, lead extraction, meeting briefs, deliverables) goes through
acquire_groq_slot() first. The API process and every Celery worker share
one budget through a Redis fixed-window counter, so eight concurrent
extractions plus a triage run can't stack up past the account's per-minute
limit and turn into a burst of 429s.

If Redis is unreachable the limiter degrades to a per-process sliding
window rather than blocking LLM work on a dead broker.

All callers are synchronous (they run in worker threads or Celery tasks),
so this blocks with time.sleep — never call it from the event loop itself.
"""
from __future__ import annotations

import logging
import random
import threading
import time
from collections import deque

from backend.app.core.settings import settings

logger = logging.getLogger(__name__)

_REDIS_KEY_PREFIX = "arcagent:groq:rpm:"
# Give up waiting after this long and let the call through: the provider's
# own 429 handling (retry with backoff) is still in place downstream.
_MAX_WAIT_SECONDS = 180.0

_redis_client = None
_redis_lock = threading.Lock()
_redis_down_until = 0.0

_local_lock = threading.Lock()
_local_calls: deque[float] = deque()


def _get_redis():
    global _redis_client, _redis_down_until
    if time.monotonic() < _redis_down_until:
        return None
    with _redis_lock:
        if _redis_client is None:
            try:
                import redis

                client = redis.Redis.from_url(settings.redis_url, socket_timeout=2, socket_connect_timeout=2)
                client.ping()
                _redis_client = client
            except Exception as exc:
                logger.warning("Groq rate limiter: Redis unavailable (%s); using per-process limit", exc)
                _redis_down_until = time.monotonic() + 60
                return None
        return _redis_client


def _try_redis(limit: int) -> float | None:
    """Returns 0 if a slot was taken, seconds to wait if the window is full,
    or None if Redis can't be used."""
    global _redis_client, _redis_down_until
    client = _get_redis()
    if client is None:
        return None
    now = time.time()
    window = int(now // 60)
    key = f"{_REDIS_KEY_PREFIX}{window}"
    try:
        pipe = client.pipeline()
        pipe.incr(key)
        pipe.expire(key, 120)
        count = pipe.execute()[0]
    except Exception as exc:
        logger.warning("Groq rate limiter: Redis error (%s); using per-process limit", exc)
        _redis_client = None
        _redis_down_until = time.monotonic() + 60
        return None
    if count <= limit:
        return 0.0
    return (window + 1) * 60 - now


def _try_local(limit: int) -> float:
    now = time.monotonic()
    with _local_lock:
        while _local_calls and now - _local_calls[0] >= 60:
            _local_calls.popleft()
        if len(_local_calls) < limit:
            _local_calls.append(now)
            return 0.0
        return 60 - (now - _local_calls[0])


def acquire_groq_slot() -> None:
    """Blocks until a Groq call fits in the per-minute budget."""
    limit = settings.groq_max_calls_per_minute
    if limit <= 0:
        return
    deadline = time.monotonic() + _MAX_WAIT_SECONDS
    while True:
        wait = _try_redis(limit)
        if wait is None:
            wait = _try_local(limit)
        if wait <= 0:
            return
        if time.monotonic() + wait > deadline:
            logger.warning("Groq rate limiter: waited %.0fs, letting call through", _MAX_WAIT_SECONDS)
            return
        # Jitter so every waiter doesn't hit the next window at once.
        time.sleep(wait + random.uniform(0.05, 1.0))
