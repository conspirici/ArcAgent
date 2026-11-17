"""Process-local runtime state for the API: live scrape status, the recent
log ring buffer shown in the UI, the /ws/intelligence broadcaster and
supervised background tasks."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

from fastapi import WebSocket

from backend.app.core.logging_utils import get_logger

logger = get_logger("arcagent.runtime")


class IntelligenceWSManager:
    """Broadcasts scrape progress (new products, run start/finish) to every
    connected /ws/intelligence client, in-process. Runs in the same asyncio
    event loop as run_extraction_for_asset, so no external pub/sub (Redis
    etc.) is needed — this only covers extractions triggered through the API
    process itself (manual "Add & Scrape" / "Scrape now"), not the Celery
    weekly monitor, which runs in a separate worker process nobody is
    watching live."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)

    async def broadcast(self, message: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        for ws in self._connections:
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._connections.discard(ws)


ws_manager = IntelligenceWSManager()

BACKGROUND_TASKS: set[asyncio.Task[Any]] = set()
RUN_STATE: dict[str, Any] = {
    "status": "idle",
    "phase": "idle",
    "message": "Ready",
    "asset_id": None,
    "asset_name": None,
    "url": None,
    "run_id": None,
    "updated_at": datetime.utcnow().isoformat(timespec="seconds"),
}
LOG_BUFFER: list[dict[str, Any]] = []


def log(message: str, level: str = "INFO") -> None:
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = {"timestamp": stamp, "level": level, "message": message}
    LOG_BUFFER.append(entry)
    del LOG_BUFFER[:-500]
    logger.log(getattr(logging, level.upper(), logging.INFO), message, extra={"timestamp": stamp})


def set_state(**fields: Any) -> None:
    RUN_STATE.update(fields)
    RUN_STATE["updated_at"] = datetime.utcnow().isoformat(timespec="seconds")


def schedule_background(coro: Any) -> None:
    task = asyncio.create_task(coro)
    BACKGROUND_TASKS.add(task)

    def _consume_exception(done: asyncio.Task) -> None:
        try:
            done.result()
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            log(f"Background task failed: {exc}", level="WARNING")
        finally:
            BACKGROUND_TASKS.discard(done)

    task.add_done_callback(_consume_exception)





