# ArcAgent — Enterprise AI Operations Platform

> Modular AI-powered operations assistant that automates daily account management, email triage, pipeline tracking, and competitor e-commerce price monitoring.

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-15-000000?logo=next.js&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-336791?logo=postgresql&logoColor=white)
![License](https://img.shields.io/badge/License-Proprietary-red)

---

## Overview

ArcAgent is a full-stack, AI-native operating system designed to replace repetitive daily triage and monitoring work with structured, reliable automation.

At its core, a **FastAPI & PostgreSQL** backend (with Celery workers for scheduled jobs and crawl4ai/Groq-based extraction) manages state and automation, and a **Next.js** dashboard provides human-in-the-loop oversight.

### Key Features
- **Competitor Intelligence** — Tiered extraction (Shopify JSON → JSON-LD → browser render → Groq LLM) with price/stock/variant change detection, history, and Excel / Google Sheets export.
- **AI Email Triage** — Classifies inbound Gmail, drafts replies, and routes to Review / Send / Hold / Delete with human approval.
- **Pipeline, Leads & Meetings** — Staged Lead/Client CRM, auto lead intake and tier scoring, ClickUp + Google Sheets sync, pre-meeting briefs, and deliverable generation.
- **Daily Orchestration** — Celery beat runs the full daily sequence (email scan, stage advance, overdue sync, re-score, dormant check, digest) plus calendar, hold-reminder and weekly jobs.
- **Human-in-the-Loop Dashboard** — Next.js UI with Firebase sign-in, notifications and an allowlist; AI output is reviewed before anything is sent.

---

## System Architecture

```text
ArcAgent/
├── backend/app/
│   ├── main.py            # FastAPI app factory: CORS, lifespan, routers
│   ├── core/              # settings, database, models, auth, Celery, Redis runtime state
│   └── modules/           # one package per area: router → service → repository
│       ├── intelligence/     # Module 1 (+ extractor, change detection, export, Celery tasks)
│       ├── email/            # Module 2
│       ├── pipeline/ leads/ meetings/ deliverables/   # Modules 3–6
│       └── notifications/ orchestration/ system/
├── web/                   # Next.js dashboard (Vercel)
├── db/                    # Alembic migrations
├── deploy/                # Caddyfile, backup image, deploy script
├── tests/                 # pytest suite (Postgres + Redis)
├── docs/                  # ARCHITECTURE, DEPLOYMENT, SRS/SDD, module plans
└── archive/               # reference-only code, not used or deployed
```

Two images are built from one `Dockerfile`:
- a slim **api** image, used by the API, the default Celery worker, beat and migrations;
- a **browser** image with Playwright Chromium, used by the scraping worker on the `browser` queue.

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) and [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md).

### The Tech Stack

| Layer | Technology | Purpose |
|-------|-----------|---------|
| **Frontend** | Next.js (App Router), React, plain CSS | Human-in-the-loop dashboard. |
| **Backend API** | FastAPI, Pydantic, Firebase Auth | REST layer, validation, auth. |
| **Database** | PostgreSQL, SQLAlchemy, Alembic | ACID-compliant relational data storage and schema migrations. |
| **Jobs** | Celery + Redis | Scheduled orchestration; scraping on a dedicated browser queue; shared runtime state. |
| **Deploy** | Docker (arm64), Caddy, Cloudflare, GitHub Actions → GHCR | CI on every PR, automatic deploys from `main`, nightly backups to OCI Object Storage. |
| **Inference** | Groq API, Llama 3.3 70B | High-speed LLM inference for classification, drafting, and extraction. |

---

## Modules

All six modules are implemented. The SRS/SDD compliance audit is closed (see `docs/gap_closure_plan.md`; developer guide in `docs/ARCHITECTURE.md`).

| # | Module | Status | Description |
|---|--------|--------|-------------|
| 1 | **Competitor Intelligence** | ✅ Implemented | Crawls e-commerce sites, extracts pricing/stock, detects changes, exports to Excel/Google Sheets. |
| 2 | **Email Triage & Drafts** | ✅ Implemented | Classifies Gmail, flags action items, drafts replies, routes Review/Send/Hold/Delete. |
| 3 | **Pipeline & Client Tracker** | ✅ Implemented | Staged pipelines, stall/overdue alerts, auto-advance, ClickUp + Google Sheets sync. |
| 4 | **New Lead Classification** | ✅ Implemented | Auto-creates and tier-scores leads from unmatched inbound email. |
| 5 | **Meeting Brief Generator** | ✅ Implemented | Pre-meeting briefs and post-meeting follow-up scans via Google Calendar. |
| 6 | **Deliverable Generator** | ✅ Implemented | Template-based client deliverables. |

**Project status:** feature-complete, with production deployment set up: backend restructure, a scraping worker queue, arm64 images, CI/CD and backups (see `docs/DEPLOYMENT.md`).

---

## Setup & Local Development

### 1. Database Setup
ArcAgent requires a running PostgreSQL instance. 
Create a database and update `.env`:
```bash
DATABASE_URL=postgresql://arcagent:arcpassword@localhost:5432/arcagent
```
Run Alembic migrations to build the schema:
```bash
alembic -c db/alembic.ini upgrade head
```

### 2. Backend API
Install dependencies and run the FastAPI server:
```bash
pip install -r requirements-dev.txt
python main.py
```
*API runs on `http://localhost:8000`*

### 3. Frontend Dashboard
Install Node dependencies and start the Next.js dev server:
```bash
cd web
npm install
npm run dev
```
*Dashboard runs on `http://localhost:3000`*

### 4. Background workers (optional locally)
```bash
celery -A backend.app.core.celery_app worker -Q default --loglevel=info   # jobs
celery -A backend.app.core.celery_app worker -Q browser --loglevel=info   # scrapes (playwright install chromium)
celery -A backend.app.core.celery_app beat --loglevel=info                # schedules
```
Scrapes started from the UI run on the `browser` worker, so start it (plus Redis) to use Competitor Intelligence locally.
Or run everything with `docker compose up --build`.

### 5. Tests
```bash
ruff check .
python -m pytest             # requires Postgres at DATABASE_URL (and Redis for some tests)
```

### 6. Configurations
Ensure all OAuth credentials, Firebase service accounts, and API keys are properly placed in the `config/` directory as specified in `.env.example`.
