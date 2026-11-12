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

The codebase has been meticulously structured into a multi-package, enterprise-ready repository:

```text
ArcAgent/
├── backend/            # FastAPI REST API
│   ├── models.py          # SQLAlchemy ORM definitions
│   ├── db.py              # Engine/session + Module 1 data access
│   ├── tasks.py           # Celery tasks (daily orchestration, watchers)
│   ├── *_api.py           # Route handlers (email, setup/CRM, notifications)
│   └── *_service.py       # Integrations (ClickUp, Sheets, Calendar, digest)
├── web/                # Next.js Frontend App
│   ├── app/               # App Router pages and layouts
│   └── components/        # Reusable UI components
├── db/                 # Alembic database migrations
├── config/             # Secure credentials (gitignored)
├── tests/              # pytest suite (needs Postgres)
├── docs/               # SRS, SDD, per-module plans, gap-closure audit
└── archive/            # Reference-only code, not used or deployed
```

### The Tech Stack

| Layer | Technology | Purpose |
|-------|-----------|---------|
| **Frontend** | Next.js (App Router), React, plain CSS | Human-in-the-loop dashboard. |
| **Backend API** | FastAPI, Pydantic, Firebase Auth | REST layer, validation, auth. |
| **Database** | PostgreSQL, SQLAlchemy, Alembic | ACID-compliant relational data storage and schema migrations. |
| **Jobs** | Celery + Redis | Scheduled orchestration and background extraction. |
| **Inference** | Groq API, Llama 3.3 70B | High-speed LLM inference for classification, drafting, and extraction. |

---

## Modules

All six modules are implemented. The SRS/SDD compliance audit is closed (see `docs/gap_closure_plan.md`).

| # | Module | Status | Description |
|---|--------|--------|-------------|
| 1 | **Competitor Intelligence** | ✅ Implemented | Crawls e-commerce sites, extracts pricing/stock, detects changes, exports to Excel/Google Sheets. |
| 2 | **Email Triage & Drafts** | ✅ Implemented | Classifies Gmail, flags action items, drafts replies, routes Review/Send/Hold/Delete. |
| 3 | **Pipeline & Client Tracker** | ✅ Implemented | Staged pipelines, stall/overdue alerts, auto-advance, ClickUp + Google Sheets sync. |
| 4 | **New Lead Classification** | ✅ Implemented | Auto-creates and tier-scores leads from unmatched inbound email. |
| 5 | **Meeting Brief Generator** | ✅ Implemented | Pre-meeting briefs and post-meeting follow-up scans via Google Calendar. |
| 6 | **Deliverable Generator** | ✅ Implemented | Template-based client deliverables. |

**Project status:** feature-complete. Remaining work is deployment hardening (backend restructure, scraping on a dedicated worker queue, production images, CI).

---|--------|--------|-------------|
| 1 | **Competitor Intelligence** | ✅ Implemented | Swarm agents autonomously crawl e-commerce sites, extract pricing/stock data, and store historical trends in Postgres. Exportable via the UI. |
| 2 | **Email Triage & Drafts** | ✅ Implemented | Scans connected inboxes, flags action items, generates high-confidence draft replies, and categorizes into Review/Send/Hold/Delete. |
| 3 | **Pipeline & Client Tracker** | 🔨 Next Up | Tracks 8-stage sales pipelines and 7-step client processes. Flags overdue stages and auto-progresses accounts based on triggers. |
| 4 | **Lead Scoring** | 📋 Planned | Auto-scores inbound leads using a 4-factor AI model to determine pipeline routing. |
| 5 | **Brief Generator** | 📋 Planned | Integrates with Calendar to auto-generate pre-meeting context briefs. |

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

### 4. Background worker (optional locally)
```bash
celery -A backend.celery_app worker --loglevel=info
celery -A backend.celery_app beat --loglevel=info
```
Or run everything with `docker compose up --build`.

### 5. Tests
```bash
python -m pytest tests/ -v   # requires Postgres at DATABASE_URL
```

### 6. Configurations
Ensure all OAuth credentials, Firebase service accounts, and API keys are properly placed in the `config/` directory as specified in `.env.example`.
