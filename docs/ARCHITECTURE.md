# ArcAgent Architecture & Developer Guide

Repo layout, commands, and architecture notes for working on ArcAgent.

## What this is

ArcAgent is a full-stack AI operations platform: a FastAPI + PostgreSQL backend, and a Next.js dashboard. It replaces manual competitor-price monitoring and inbox triage with automated, human-in-the-loop workflows.

Modules (per README):
1. **Competitor Intelligence** (implemented) — crawls e-commerce sites, extracts pricing/stock, stores history.
2. **Email Triage & Drafts** (implemented) — classifies inbound Gmail messages, drafts replies, routes to Review/Send/Hold/Delete.
3. **Pipeline & Client Tracker** (implemented) — Leads/Clients CRM with staged pipelines (`setup_api.py`; UI at `/pipeline`, `/setup`); stage/step alert rules, stall/overdue detection, and ClickUp + Google Sheets sync all live in `clickup_service.py` / `google_sheets_service.py`.
4. **New Lead Classification** (implemented) — `lead_intake.py` / `lead_extractor.py` auto-create Leads from unmatched inbound email and score/tier them (`tier_scoring.py`).
5. **Meeting Brief Generator** (implemented) — `calendar_service.py` / `meeting_brief.py`; a short-interval Celery task (`run_calendar_watcher`, every 30 min) emails a brief before same-day meetings and scans post-meeting notes for follow-ups.
6. **Deliverable Generator** (implemented) — `deliverable_generator.py` / `deliverable_templates/`.

See `docs/gap_closure_plan.md` for the full SRS/SDD compliance audit (status: all closable gaps resolved as of 2026-09-19) and `docs/module{3,4,5,6}_*.md` / `docs/orchestration_completion_plan.md` for per-module design history.

## Commands

Backend (run from repo root):
```bash
pip install -r requirements-dev.txt          # runtime (pinned) + test/lint tools
python main.py                              # runs FastAPI on :8000 (uses main:app via uvicorn)
alembic -c db/alembic.ini upgrade head       # apply DB migrations (the app never creates tables itself)
alembic -c db/alembic.ini revision --autogenerate -m "message"   # new migration
celery -A backend.app.core.celery_app worker --loglevel=info   # background task worker
celery -A backend.app.core.celery_app beat --loglevel=info      # scheduled task trigger (daily/weekly jobs)
```

Frontend (run from `web/`):
```bash
npm install
npm run dev      # Next.js dev server on :3000
npm run build
npm start
```

Full stack via Docker (Postgres + Redis + API + Celery worker + beat):
```bash
docker compose up --build   # a one-off `migrate` service runs `alembic upgrade head` before api/worker/beat start
```

`tests/` holds a pytest suite covering core deterministic business logic (tier scoring, alert dedup, stage auto-advance, draft-audit labeling, digest urgency, proposal wiring — see `docs/gap_closure_plan.md` Phase 5). It requires a live Postgres reachable at `DATABASE_URL` (e.g. via `docker compose up`) — the suite provisions its own `arcagent_test` database on that same server and never touches real data (each test runs inside a rolled-back transaction). Run with `python -m pytest tests/ -v`. There is still no lint/format script wired up (black/isort/flake8 are in requirements-dev.txt but unconfigured).

## Architecture

### Backend request flow
`main.py` is the FastAPI entrypoint. It mounts routers behind Firebase auth (`Depends(get_current_user)` from `backend/auth.py`, which verifies a Firebase ID token from the `Authorization: Bearer` header):
- `backend/module2_api.py` (`/api/email/*`) — email triage (Module 2)
- `backend/setup_api.py` (`/api/setup/contacts/*`) — Leads/Clients CRM (Module 3), despite the filename
- `backend/notification_api.py` (`/api/notifications/*`)
- Module 1 (competitor intelligence) routes are defined directly in `main.py` (`/api/assets`, `/api/extract`, etc.), not in a separate router.

The live UI pages are `web/app/{triage,intelligence,pipeline,setup}/page.jsx`, wired via `web/app/layout.jsx`'s sidebar nav. (Orphaned WIP that predated the SRS/SDD — `backend/generic_api.py`/`agent_api.py`, the dead frontend tabs `AITab.jsx`/`AgentTab.jsx`/`GenericScraperTab.jsx`/`SearchTab.jsx`, `intelligence/page_temp.jsx`, and the broken `login/page.jsx` — was deleted 2026-09-20; see git history if you need to resurrect any of it.)

Auth: Firebase Google popup sign-in, handled entirely client-side in `web/app/components/AuthProvider.jsx` (wraps the whole app in `layout.jsx`); `fetchWithAuth()` there attaches the Firebase ID token to API calls. There is no separate email/password login page. Gmail OAuth is a second, independent mechanism: server-side Google OAuth2 flow for reading/sending email (both halves in `backend/module2_api.py`: the authenticated `/api/email/oauth/url` returns Google's consent URL for the frontend to navigate to, and the public `/auth/google/callback` — mounted without the auth dependency via `public_router` — accepts only states issued by it), storing tokens against an `EmailAccount` row.

### Data layer
- `backend/models.py` — single SQLAlchemy `Base` with all tables across modules: Module 1 (`Asset`, `Product`, `Run`, `ProductSnapshot`, `UnverifiedUrl`, `UsageLog`), Module 2 (`CrmEntity`, `EmailAccount`, `EmailMessage`, `EmailDraft`, `EmailActionItem`, `EmailTriageRun`, `EmailProcessed`, `LlmDailyUsage`, `Notification`), Modules 3–6 (`Lead`, `Client`, `Alert`, `Proposal`, `Deliverable`, `Meeting`, `Threshold`, `OrchestrationRun`).
- `backend/db.py` — Module 1 data-access functions (session-per-call pattern via `SessionLocal()`, a global `threading.RLock()` around writes). Module 2 has its own store in `backend/module2_store.py`; Module 2 business logic lives in `backend/module2_service.py` (email classification, drafting, Gmail sync) separate from `module2_api.py` (routes).
- Migrations: Alembic is the only schema owner (no `create_all` at startup), config at `db/alembic.ini`, scripts in `db/alembic/versions/`. The chain starts from a squashed baseline (`b7d3f1a9c2e4_baseline.py`, reusing the old head's ID so existing DBs need no stamp); the pre-squash history is kept in `db/alembic/legacy_versions/` for reference only. `backend/db.py` owns the single engine/`SessionLocal` for the process — import it, don't create another engine. `DATABASE_URL` (Postgres) is read from `.env`; `backend/settings.py` centralizes all env config as a pydantic `Settings` object (`from backend.settings import settings`).

### Background jobs
`backend/celery_app.py` defines the Celery app (Redis broker/backend) and a beat schedule: daily orchestration (07:00 — the full 12-task SDD §5 sequence: email scan, pipeline stage auto-advance, ClickUp overdue-task sync, tier re-score, dormant check, draft audit, calendar meeting prep, Google Sheets CRM export, digest delivery), a 30-min calendar watcher (`run_calendar_watcher` — meeting briefs + post-meeting notes scan, fully implemented, not a stub), an hourly hold-reminders check, a weekly (Sunday 03:00) product monitor, and a weekly (Monday 06:00) client status report. Task implementations are in `backend/tasks.py`, which imports `main.run_extraction_for_asset` locally to avoid a circular import.

Integration services live at the repo root of `backend/`: `clickup_service.py`, `google_sheets_service.py`, `calendar_service.py`, `deliverable_generator.py`. (A third, undocumented Trello sync previously lived in `setup_api.py` — removed as a scope divergence from the SRS/SDD, which spec ClickUp + Google Sheets only; its unused `TRELLO_*` env vars were removed 2026-09-20.)

### Extraction
- `backend/extractor.py` — Module 1's extraction path used by `main.py` (`discover_products`, `extract_product`), built on `crawl4ai`/Groq. Tiers, cheapest first: Shopify `/products.json` → JSON-LD (handles `@graph`, `ProductGroup`, `priceSpecification`) from a plain fetch → browser render → Groq LLM. A result is only saved as a Product if it has a priced offer (`result_has_price`); LLM output must also pass `is_product_page` and have its prices found verbatim on the page, otherwise the URL goes to Unverified (`NoProductDataError`). A product's identity is the discovered URL, never a URL read from the page. Discovery prefers product sitemaps and is capped by `MODULE1_MAX_PRODUCTS` (a truncated run skips delisting).
- `backend/product_changes.py` — Module 1 change detection (pure diff rules: price, stock, discount, variants, new, delisted, relisted). `db.upsert_product` persists diffs as `ProductChange` rows; `db.reconcile_missing_products` delists products a complete run no longer finds (refusing mass delistings). Surfaced via `/api/changes`, `/api/products/{id}/history`, a per-run `PRODUCT_CHANGES` notification, the daily digest, and the Intelligence page's Changes tab. Tests: `tests/test_module1_extraction.py` (incl. a real WooCommerce fixture in `tests/fixtures/module1/`) and `tests/test_product_changes.py`.
- `backend/product_export.py` — Module 1 export: one pure `build_workbook()` (Summary / Products / Variants sheets) rendered to .xlsx (`GET /api/export/products.xlsx[?asset_id=]`) or uploaded via Drive with conversion to a native Google Sheet in the connected Gmail account's "ArcAgent - Competitor Exports" folder (`POST /api/export/products/google-sheet`; latest link stored on `Asset.last_sheet_url`). Scraped text is always written as a string, never a formula. Tests: `tests/test_product_export.py`.
- `archive/` — reference-only code, never imported or deployed: the abandoned `ai_engine/` swarm framework plus `goal_listener.py` / `generic_extractor.py` (see `archive/README.md`). Don't build on it.

### Frontend
Next.js App Router (`web/app/`), no `src/` dir. `layout.jsx` renders the shared shell (sidebar nav, `AuthProvider`, `ToastProvider`, `NotificationCenter`) around whichever route is active; routes map 1:1 to modules (`/triage`, `/intelligence`, `/pipeline`, `/setup`). Styling is plain CSS (`globals.css`) plus inline styles, not a component/utility framework. `web/app/firebase.js` is the Firebase client init.

### Config & secrets
`config/` holds gitignored credential files referenced by `.env` (Firebase service account, Gmail OAuth client secret/token); it is excluded from the Docker image and mounted at runtime (see `config/README.md`). Deployment target: `web/` on Vercel (`NEXT_PUBLIC_API_BASE_URL`, see `web/.env.example`; all frontend API calls go through `fetchWithAuth('/api/...')`, which resolves against it via `web/app/apiConfig.js`), backend via docker-compose on an Oracle ARM64 VM behind Caddy + Cloudflare. Backend public URLs, CORS and the sign-in allowlist (`ALLOWED_EMAILS` / `ALLOWED_EMAIL_DOMAINS`, enforced in `backend/auth.py`) are all settings. `.env.example` documents every environment variable grouped by module — copy it to `.env` and fill in per-module credentials only for the modules you're touching (Groq key for Modules 1/2, Gmail OAuth for Module 2, Firebase for auth).
