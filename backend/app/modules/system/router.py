"""Health checks, live run status and the recent-log feed."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse, Response

from backend.app.core.runtime import LOG_BUFFER, RUN_STATE
from backend.app.core.settings import settings
from backend.app.modules.email.repository import get_email_overview

FRONTEND_DIR = settings.frontend_dir

# Public: uptime probes carry no token.
router = APIRouter(tags=["system"])
# Mounted behind Firebase auth in backend.app.main.
auth_router = APIRouter(tags=["system"])


@router.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "status": "healthy"}


@router.get("/api/health")
def api_health() -> dict[str, Any]:
    return health()


@auth_router.get("/api/health/browser")
async def api_health_browser() -> dict[str, Any]:
    """Launches a real browser and renders one page, end to end. Meant to be
    hit once by hand right after deploying to a new host — in particular an
    ARM64 (e.g. Oracle Ampere A1) box, which is a different Chromium binary
    than whatever this was last verified on — not polled automatically
    (unlike /health, deliberately not wired into any uptime check, since
    launching a browser on every poll would defeat the point of capping
    render concurrency)."""
    from backend.app.modules.intelligence.extractor import check_browser_health
    return await check_browser_health()


@router.get("/")
def root() -> Response:
    index = FRONTEND_DIR / "index.html"
    if index.exists():
        return Response(index.read_text(encoding="utf-8"), media_type="text/html")
    return PlainTextResponse("ArcAgent backend is running")


@auth_router.get("/api/status")
def api_status() -> dict[str, Any]:
    return {"ok": True, **RUN_STATE, "email": get_email_overview()}


@auth_router.get("/api/logs")
def api_logs() -> dict[str, Any]:
    return {"ok": True, "logs": LOG_BUFFER[-200:]}
