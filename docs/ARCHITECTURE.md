# ArcAgent Architecture & Developer Guide

Repo layout, commands, and architecture notes for working on ArcAgent. For production, see [DEPLOYMENT.md](DEPLOYMENT.md).

## What this is

ArcAgent is a full-stack AI operations platform: a FastAPI + PostgreSQL backend with Celery workers, and a Next.js dashboard. It replaces manual competitor-price monitoring and inbox triage with automated, human-in-the-loop workflows.

| # | Module | Code |
|---|---|---|
| 1 | Competitor Intelligence | `modules/intelligence/`: crawls stores, extracts price and stock, detects changes, exports |
| 2 | Email Triage & Drafts | `modules/email/`: classifies Gmail, drafts replies, routes to Review/Send/Hold/Delete |
| 3 | Pipeline & Client Tracker | `modules/pipeline/`: Leads/Clients CRM, stage alerts, ClickUp + Google Sheets sync, tier scoring |
| 4 | New Lead Classification | `modules/leads/`: auto-creates and scores Leads from unmatched inbound email |
| 5 | Meeting Brief Generator | `modules/meetings/`: pre-meeting briefs, post-meeting notes scan |
| 6 | Deliverable Generator | `modules/deliverables/`: template-based client deliverables (`templates/`) |

`docs/gap_closure_plan.md` holds the SRS/SDD compliance audit. `docs/module{3,4,5,6}_*.md` and `docs/orchestration_completion_plan.md` hold per-module design history.

## Commands

Backend (from the repo root):
```bash
pip install -r requirements-dev.txt          # everything + pytest + ruff
alembic -c db/alembic.ini upgrade head       # apply migrations (the app never creates tables)
alembic -c db/alembic.ini revision --autogenerate -m "message"
python main.py                               # API on :8000
celery -A backend.app.core.celery_app worker -Q default --loglevel=info   # orchestration/email/CRM jobs
celery -A backend.app.core.celery_app worker -Q browser --loglevel=info   # scrapes (needs `playwright install chromium`)
celery -A backend.app.core.celery_app beat --loglevel=info                # schedules
ruff check .                                 # lint (correctness rules, see pyproject.toml)
python -m pytest                             # tests (need Postgres + Redis, see below)
```
On Windows, add `--pool=solo` to the worker commands.

Frontend (from `web/`): `npm install`, then `npm run dev` (:3000) or `npm run build`.

Full stack in Docker: `docker compose up --build` (Postgres, Redis, migrate, api, worker, worker-browser, beat).

**Tests.** `tests/` needs a live Postgres at `DATABASE_URL`; the suite creates its own `arcagent_test` database and runs each test inside a rolled-back transaction. Tests that touch Redis skip themselves if `REDIS_URL` is unreachable. CI runs everything, including the Alembic chain, against real services (`.github/workflows/ci.yml`).

## Architecture

### Layout
```
main.py                     dev entrypoint (python main.py); production runs backend.app.main:app
backend/app/
  main.py                   create_app(): CORS, lifespan, router wiring (auth applied here)
  core/                     cross-cutting infrastructure
    settings.py             all env config as a pydantic Settings object
    database.py             the one engine / SessionLocal / get_session / session_scope
    models.py               single SQLAlchemy Base with every table
    auth.py                 Firebase ID-token verification + sign-in allowlist
    celery_app.py           Celery app, queues, routes, beat schedule
    redis_client.py         shared sync/async Redis clients
    runtime.py              Redis-backed run status, log feed, WebSocket event relay
    llm_rate_limit.py       global Groq calls-per-minute budget
  modules/<area>/           router.py (HTTP) → service.py (logic) → repository.py (data)
    intelligence/           + extractor.py, changes.py, export.py, formatting.py, tasks.py
    email/  pipeline/  leads/  meetings/  deliverables/  notifications/  orchestration/  system/
db/alembic/                 migrations (only schema owner)
deploy/                     Caddyfile, backup image, deploy.sh
```

Not every module is split as cleanly as `intelligence/`. `pipeline/router.py` (the Leads/Clients CRM) still runs most of its queries inside its route handlers.

### Requests and auth
`backend/app/main.py` mounts every router. Everything except four routes requires `Depends(get_current_user)`, which verifies a Firebase ID token from `Authorization: Bearer`. The four public routes are `/health`, `/api/health`, `/` and Google's `/auth/google/callback`. The WebSocket `/ws/intelligence` authenticates itself through `?token=`. `tests/test_route_auth.py` calls every route without a token and fails if any non-public route answers anything but 401.

Route handlers that only do synchronous work (SQLAlchemy, Groq, Google APIs) are plain `def`, so FastAPI runs them in its threadpool. Only handlers that genuinely await something are `async def`.

Sign-in is Firebase's Google popup, handled client-side in `web/app/components/AuthProvider.jsx`; `fetchWithAuth()` attaches the ID token. Gmail OAuth is separate and server-side (`modules/email/router.py`):
- `/api/email/oauth/url` returns the consent URL and stores the PKCE verifier in Redis under the OAuth `state` (10-minute TTL).
- The public callback accepts only a state it can GETDEL from Redis, so each state works once. The callback can land on any API process.

### Processes and queues
| Process | Runs |
|---|---|
| API (uvicorn, several workers) | HTTP + WebSocket. Never launches a browser. |
| `worker` (`-Q default`) | `orchestration.*` tasks: daily orchestration (07:00), calendar watcher (30 min), hold reminders (hourly), weekly status reports. |
| `worker-browser` (`-Q browser`) | `intelligence.*` tasks: store extraction, unverified retries, weekly product monitor (Sun 03:00), browser health check. |
| `beat` | The schedule in `core/celery_app.py`. |

Scrape endpoints (`POST /api/assets/{id}/extract`, `/api/extract`, and `POST /api/assets` with `scrape_now`) enqueue `intelligence.extract_asset` and return at once.

The two retry endpoints behave differently:
- **Single retry** waits up to 85 s for its result (under Cloudflare's 100 s proxy limit), then answers `queued`.
- **Retry-all** returns immediately. Its summary arrives as a `retry_all_finished` event.

Cross-process state lives in Redis (`core/runtime.py`):
- **Live run status** (`/api/status`) and the **recent log feed** (`/api/logs`).
- **Progress events.** Workers call `publish_event()`. Each API process relays the `arcagent:intelligence:events` channel to its own `/ws/intelligence` sockets.
- If Redis is down, these degrade to process-local fallbacks rather than failing a scrape.

Runs can't lock a store forever:
- A `Run` row heartbeats (`heartbeat_at`) as it progresses.
- `has_active_run()` fails rows that have been stale for `RUN_STALE_MINUTES`.
- A cancelled run (shutdown) marks itself failed.
- API startup and worker startup both sweep stale rows.

Celery uses `acks_late` with `prefetch=1`, so a worker killed mid-task re-queues it.

### Data layer
- **`core/models.py`** holds every table:
  - Module 1: `Asset`, `Product`, `ProductChange`, `Run`, `ProductSnapshot`, `UnverifiedUrl`, `UsageLog`
  - Module 2: `CrmEntity`, `EmailAccount`, `EmailMessage`, `EmailDraft`, `EmailActionItem`, `EmailTriageRun`, `EmailProcessed`, `LlmDailyUsage`, `Notification`
  - Modules 3–6: `Lead`, `Client`, `Alert`, `Proposal`, `Deliverable`, `Meeting`, `Threshold`, `OrchestrationRun`
- **`core/database.py`** owns the single engine. Import `SessionLocal` / `get_session` from it; never create another engine.
- **Repository functions** take an optional `session=` so they can join a caller's transaction (tests do this).
- **Module 1 writes are safe across processes without a process lock.** Assets and unverified URLs use `INSERT … ON CONFLICT DO UPDATE`. Products are read with `SELECT … FOR UPDATE` (the change diff needs the previous values) and created with `INSERT … ON CONFLICT DO NOTHING`.
- **Migrations:** Alembic (`db/alembic.ini`, `db/alembic/versions/`). The chain starts at a squashed baseline (`b7d3f1a9c2e4`); `db/alembic/legacy_versions/` is reference only.

### Extraction (Module 1)
- **`extractor.py`** (`discover_products`, `extract_product`) tries tiers cheapest first: Shopify `/products.json` → JSON-LD from a plain fetch → browser render → Groq LLM.
  - A product is saved only if it has a priced offer.
  - LLM output must also pass `is_product_page` and have its prices found verbatim on the page; otherwise the URL goes to Unverified.
  - Product identity is the discovered URL.
  - Discovery is capped by `MODULE1_MAX_PRODUCTS`; a truncated run skips delisting.
  - Renders are capped across all processes by a Redis semaphore (`MAX_CONCURRENT_RENDERS`).
- **`changes.py`** holds the pure diff rules: price, stock, discount, variants, new, delisted, relisted. `repository.upsert_product` persists them as `ProductChange` rows, and `reconcile_missing_products` delists products a complete run no longer finds (it refuses mass delistings).
- **`export.py`** builds one pure `build_workbook()` and renders it as .xlsx or as a Google Sheet in the connected Gmail account's Drive.
- **Groq budget.** Every Groq call in the codebase first calls `core/llm_rate_limit.acquire_groq_slot()`: one `GROQ_MAX_CALLS_PER_MINUTE` budget for all processes (a Redis fixed window, falling back to a per-process limit).
- **`archive/`** is reference-only code, never imported or deployed.

### Frontend
Next.js App Router (`web/app/`). `layout.jsx` renders the shell (sidebar, `AuthProvider`, `ToastProvider`, `NotificationCenter`); there is one route per module area. Styling is plain CSS (`globals.css`). Live scrape progress comes from `/ws/intelligence` (`components/ActivityProvider.jsx`).

### Config & secrets
- **`config/`** holds the gitignored credential files referenced by `.env`. They are excluded from images and mounted at runtime (writable by uid 10001).
- **`.env.example`** documents every variable.
- **Hosting:** `web/` deploys to Vercel (`NEXT_PUBLIC_API_BASE_URL`); the backend runs from `compose.prod.yml` on an Oracle arm64 VM behind Caddy and Cloudflare (see [DEPLOYMENT.md](DEPLOYMENT.md)).
- **Settings, not code:** public URLs, CORS and the sign-in allowlist (`ALLOWED_EMAILS` / `ALLOWED_EMAIL_DOMAINS`).
