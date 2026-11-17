"""Health checks, live run status and the recent-log feed."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse, Response

from backend.app.core.runtime import get_logs, get_state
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
def api_health_browser() -> dict[str, Any]:
    """Launches a real browser and renders one page, end to end. Meant to be
    hit once by hand right after deploying to a new host — in particular an
    ARM64 (e.g. Oracle Ampere A1) box, which is a different Chromium binary
    than whatever this was last verified on — not polled automatically
    (unlike /health, deliberately not wired into any uptime check, since
    launching a browser on every poll would defeat the point of capping
    render concurrency).

    Runs on the browser worker (the API image has no Chromium), so this also
    proves the worker is consuming the `browser` queue."""
    from celery.exceptions import TimeoutError as CeleryTimeoutError

    from backend.app.modules.intelligence.tasks import browser_health

    try:
        return browser_health.delay().get(timeout=85)
    except CeleryTimeoutError:
        return {"ok": False, "error": "Browser worker did not answer within 85s (is worker-browser running?)"}


@router.get("/")
def root() -> Response:
    index = FRONTEND_DIR / "index.html"
    if index.exists():
        return Response(index.read_text(encoding="utf-8"), media_type="text/html")
    return PlainTextResponse("ArcAgent backend is running")


@auth_router.get("/api/status")
def api_status() -> dict[str, Any]:
    return {"ok": True, **get_state(), "email": get_email_overview()}


@auth_router.get("/api/logs")
def api_logs() -> dict[str, Any]:
    return {"ok": True, "logs": get_logs(200)}
