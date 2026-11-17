"""Shared Redis connections (sync and asyncio) for runtime state that must be
visible to every API worker process and Celery worker: live run status,
the recent-log feed, Gmail OAuth handshakes and scrape progress events."""
from __future__ import annotations

import threading

import redis
import redis.asyncio as aioredis

from backend.app.core.settings import settings

_lock = threading.Lock()
_sync_client: redis.Redis | None = None


def get_redis() -> redis.Redis:
    """Process-wide sync client (thread-safe connection pool)."""
    global _sync_client
    if _sync_client is None:
        with _lock:
            if _sync_client is None:
                _sync_client = redis.Redis.from_url(
                    settings.redis_url,
                    decode_responses=True,
                    socket_timeout=5,
                    socket_connect_timeout=5,
                    health_check_interval=30,
                )
    return _sync_client


def new_async_redis() -> aioredis.Redis:
    """A fresh asyncio client. Callers own it (and close it): asyncio clients
    are bound to the event loop that created them, so they can't be shared
    module-wide the way the sync client is."""
    return aioredis.Redis.from_url(settings.redis_url, decode_responses=True)
