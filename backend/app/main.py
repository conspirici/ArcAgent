"""FastAPI application: middleware, lifespan and router wiring.

Layout: backend/app/core holds cross-cutting infrastructure (settings,
database, auth, Celery, runtime state); backend/app/modules/<name> holds one
feature area each, split into router (HTTP) → service (business logic) →
repository (data access).
"""
from __future__ import annotations

import asyncio
import sys
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.core.auth import get_current_user
from backend.app.core.logging_utils import configure_logging
from backend.app.core.runtime import log, ws_manager
from backend.app.core.settings import settings
from backend.app.modules.deliverables.router import router as deliverables_router
from backend.app.modules.email.repository import init_module2_store
from backend.app.modules.email.router import public_router as email_public_router
from backend.app.modules.email.router import router as email_router
from backend.app.modules.intelligence.repository import fail_stale_runs, init_db
from backend.app.modules.intelligence.router import router as intelligence_router
from backend.app.modules.intelligence.router import ws_router as intelligence_ws_router
from backend.app.modules.meetings.router import router as meetings_router
from backend.app.modules.notifications.router import router as notifications_router
from backend.app.modules.pipeline.router import router as pipeline_router
from backend.app.modules.system.router import auth_router as system_auth_router
from backend.app.modules.system.router import router as system_router

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

configure_logging(level=settings.log_level, stream=sys.stdout)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    init_db()
    init_module2_store()
    stale = fail_stale_runs()
    if stale:
        log(f"Marked {stale} interrupted extraction run(s) as failed", level="WARNING")
    # Scrapes run on the browser worker; their progress events reach this
    # process's WebSocket clients through Redis pub/sub.
    relay = asyncio.create_task(ws_manager.relay_events(), name="intelligence-event-relay")
    log("Application startup complete")
    yield
    relay.cancel()
    await asyncio.gather(relay, return_exceptions=True)
    log("Application shutdown complete")


def create_app() -> FastAPI:
    app = FastAPI(title="ArcAgent", version="1.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_origin_regex=settings.cors_origin_regex,
        # Auth is a Bearer token, never a cookie, so credentialed CORS is off.
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        # The web app reads the export's filename from here (cross-origin).
        expose_headers=["Content-Disposition"],
    )

    authed = [Depends(get_current_user)]
    # Public: health probes and Google's OAuth redirect (carries no token).
    app.include_router(system_router)
    app.include_router(email_public_router)
    # WebSocket authenticates itself via ?token= (browsers can't set headers).
    app.include_router(intelligence_ws_router)

    app.include_router(system_auth_router, dependencies=authed)
    app.include_router(intelligence_router, dependencies=authed)
    app.include_router(email_router, dependencies=authed)
    app.include_router(pipeline_router, dependencies=authed)
    app.include_router(meetings_router, dependencies=authed)
    app.include_router(deliverables_router, dependencies=authed)
    app.include_router(notifications_router, prefix="/api/notifications", dependencies=authed)
    return app


app = create_app()
