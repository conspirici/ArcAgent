"""Runtime state shared across processes through Redis.

Scrapes run in the Celery `browser` worker while the UI talks to one or more
API worker processes, so nothing here may live only in one process's memory:

- live run status (`/api/status`)  -> Redis string  arcagent:run_state
- recent log feed (`/api/logs`)    -> Redis list    arcagent:logs (last 500)
- scrape progress events           -> Redis pub/sub arcagent:intelligence:events,
  relayed by every API process to its own /ws/intelligence clients

Redis being down must never fail a scrape: every write degrades to a
process-local fallback and a (rate-limited) warning.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import WebSocket

from backend.app.core.logging_utils import get_logger
from backend.app.core.redis_client import get_redis, new_async_redis

logger = get_logger("arcagent.runtime")

STATE_KEY = "arcagent:run_state"
LOGS_KEY = "arcagent:logs"
EVENTS_CHANNEL = "arcagent:intelligence:events"
_LOG_LIMIT = 500

_IDLE_STATE: dict[str, Any] = {
    "status": "idle",
    "phase": "idle",
    "message": "Ready",
    "asset_id": None,
    "asset_name": None,
    "url": None,
    "run_id": None,
    "updated_at": None,
}

# Process-local fallbacks, used only while Redis is unreachable.
_local_state: dict[str, Any] = dict(_IDLE_STATE)
_local_logs: list[dict[str, Any]] = []
_last_redis_warning = 0.0


def _redis_failed(exc: Exception) -> None:
    global _last_redis_warning
    now = time.monotonic()
    if now - _last_redis_warning > 60:
        _last_redis_warning = now
        logger.warning("Redis unavailable for runtime state (%s); using process-local fallback", exc)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---- recent-log feed ---------------------------------------------------------

def log(message: str, level: str = "INFO") -> None:
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = {"timestamp": stamp, "level": level, "message": message}
    logger.log(getattr(logging, level.upper(), logging.INFO), message, extra={"timestamp": stamp})
    try:
        pipe = get_redis().pipeline()
        pipe.rpush(LOGS_KEY, json.dumps(entry))
        pipe.ltrim(LOGS_KEY, -_LOG_LIMIT, -1)
        pipe.execute()
    except Exception as exc:
        _redis_failed(exc)
        _local_logs.append(entry)
        del _local_logs[:-_LOG_LIMIT]


def get_logs(limit: int = 200) -> list[dict[str, Any]]:
    try:
        return [json.loads(item) for item in get_redis().lrange(LOGS_KEY, -limit, -1)]
    except Exception as exc:
        _redis_failed(exc)
        return _local_logs[-limit:]


# ---- live run status ---------------------------------------------------------

def get_state() -> dict[str, Any]:
    try:
        raw = get_redis().get(STATE_KEY)
        return {**_IDLE_STATE, **json.loads(raw)} if raw else dict(_IDLE_STATE)
    except Exception as exc:
        _redis_failed(exc)
        return dict(_local_state)


def set_state(**fields: Any) -> None:
    state = {**get_state(), **fields, "updated_at": _now_iso()}
    try:
        get_redis().set(STATE_KEY, json.dumps(state, default=str))
    except Exception as exc:
        _redis_failed(exc)
        _local_state.update(state)


# ---- scrape progress events ----------------------------------------------------

def publish_event(message: dict[str, Any]) -> None:
    """Fans a progress event out to every API process (and from there to the
    browsers on /ws/intelligence). Callable from any process."""
    try:
        get_redis().publish(EVENTS_CHANNEL, json.dumps(message, default=str))
    except Exception as exc:
        _redis_failed(exc)


class IntelligenceWSManager:
    """Holds this API process's /ws/intelligence connections and relays the
    Redis event channel to them (see relay_events, started by the lifespan)."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)

    async def broadcast(self, message: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        for ws in list(self._connections):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._connections.discard(ws)

    async def relay_events(self) -> None:
        """Runs for the life of the API process: subscribes to the event
        channel and forwards every message to local sockets, reconnecting
        with backoff if Redis drops."""
        backoff = 1.0
        while True:
            client = new_async_redis()
            try:
                pubsub = client.pubsub()
                await pubsub.subscribe(EVENTS_CHANNEL)
                backoff = 1.0
                async for item in pubsub.listen():
                    if item.get("type") != "message":
                        continue
                    try:
                        await self.broadcast(json.loads(item["data"]))
                    except Exception as exc:
                        logger.warning("Dropped malformed intelligence event: %s", exc)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                _redis_failed(exc)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)
            finally:
                try:
                    await client.aclose()
                except Exception:
                    pass


ws_manager = IntelligenceWSManager()
