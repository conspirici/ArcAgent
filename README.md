# ArcAgent — AI Operations Agent

> Modular AI-powered operations assistant that automates daily account management, email triage, pipeline tracking, and e-commerce monitoring for consulting and distribution teams.

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-15-000000?logo=next.js&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-WAL-003B57?logo=sqlite&logoColor=white)
![License](https://img.shields.io/badge/License-Proprietary-red)

---

## Overview

ArcAgent is an internal AI operations agent designed to replace repetitive daily triage work with structured, reliable automation. It reads email, monitors e-commerce listings, tracks client pipelines, and delivers prioritized morning briefings — all without human intervention after initial setup.

The system runs a **12-task daily workflow** at 07:00 every morning, covering everything from inbox scanning and lead classification to tier re-scoring and digest delivery. It integrates with Google Workspace (Gmail, Sheets, Calendar, Drive), ClickUp, and AI inference providers to maintain a single source of truth for all operational data.

### Why ArcAgent?

- **Eliminates manual triage** — Automated email classification, lead scoring, and pipeline updates replace 2+ hours of daily manual work
- **Single audit trail** — All pipeline stages, client steps, tier scores, and communications tracked in one system
- **Human-in-the-loop safety** — Draft replies are never sent automatically; every outbound email requires human approval
- **Enterprise-grade integrations** — Google Workspace, ClickUp, Groq AI, with planned Claude API support
- **Incremental deployment** — Each module is independent and can be deployed and tested separately

---

## System Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                          ArcAgent System                                │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                         │
│  ┌───────────────┐    ┌──────────────────┐    ┌──────────────────────┐  │
│  │  Next.js UI   │───▶│   FastAPI REST    │───▶│   Service Layer      │  │
│  │  (Port 3000)  │    │   (Port 8000)     │    │   (Business Logic)   │  │
│  └───────────────┘    └──────────────────┘    └──────────┬───────────┘  │
│                              │                            │              │
│                              │                   ┌────────┴────────┐     │
│                              │                   │  Data Access    │     │
│                              │                   │  (SQLite/WAL)   │     │
│                              │                   └────────┬────────┘     │
│                              │                            │              │
│  ┌───────────────────────────┴────────────────────────────┴───────────┐  │
│  │                      Module Layer                                  │  │
│  │  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐               │  │
│  │  │  Module 1   │  │  Module 2   │  │ Modules 3-6 │               │  │
│  │  │  E-Commerce │  │ Email Triage│  │  (Planned)  │               │  │
│  │  │  Monitor    │  │ & Classify  │  │             │               │  │
│  │  └──────┬──────┘  └──────┬──────┘  └─────────────┘               │  │
│  └─────────┼────────────────┼────────────────────────────────────────┘  │
│            │                │                                           │
├────────────┼────────────────┼───────────────────────────────────────────┤
│            ▼                ▼          External Services                │
│  ┌─────────────┐  ┌─────────────────┐  ┌─────────────┐                 │
│  │  Groq API   │  │  Gmail API      │  │ Google      │                 │
│  │  (AI/LLM)   │  │  (OAuth 2.0)   │  │ Sheets API  │                 │
│  └─────────────┘  └─────────────────┘  └─────────────┘                 │
│  ┌─────────────┐  ┌─────────────────┐  ┌─────────────┐                 │
│  │  ClickUp    │  │  Google Calendar│  │ Google      │                 │
│  │  API        │  │  API            │  │ Drive API   │                 │
│  └─────────────┘  └─────────────────┘  └─────────────┘                 │
└─────────────────────────────────────────────────────────────────────────┘
```

### Design Principles

| Principle | Implementation |
|-----------|---------------|
| **Separation of Concerns** | API layer → Service layer → Data access layer per module |
| **Single Responsibility** | Each module owns one operational domain (email, pipeline, e-commerce) |
| **Open/Closed** | New modules plug in via FastAPI routers without modifying existing code |
| **Dependency Inversion** | Services depend on abstractions (settings, store interfaces), not concrete implementations |
| **Fail-Safe Execution** | If a task fails, the agent logs the error and continues — it never halts the entire run |
| **Human-in-the-Loop** | All outbound emails are saved as drafts for manual approval before sending |

---

## Modules

| # | Module | Status | Description |
|---|--------|--------|-------------|
| 1 | **E-Commerce Price & Stock Monitor** | ✅ Implemented | Crawls e-commerce sites, extracts product data via AI, detects price/stock changes, writes to tracking sheet |
| 2 | **Email Triage & Classification** | 🔨 In Progress | Gmail integration, 6-category classification (Client/Lead/Distributor/Vendor/Internal/Noise), draft reply generation, action item extraction |
| 3 | **Pipeline & Client Process Tracker** | 📋 Planned | 8-stage sales pipeline + 7-step client process tracking with overdue alerts and auto-progression |
| 4 | **New Lead Classification** | 📋 Planned | 4-factor scoring model for inbound leads with automatic tier assignment and pipeline stage routing |
| 5 | **Meeting Brief Generator** | 📋 Planned | Calendar integration with auto-generated pre-meeting briefs and post-meeting action item extraction |
| 6 | **Deliverable Generator** | 📋 Planned | Templated document generation per client process step with Google Drive integration |

### Module 1 — E-Commerce Price & Stock Monitor

- Crawls any e-commerce site or marketplace listing using headless browser automation (Crawl4AI)
- Extracts product name, price, stock status, and images via Groq LLM inference
- Detects changes since last run (price deltas > 5%, stock transitions)
- Stores historical snapshots for trend analysis
- Scheduled weekly via APScheduler cron trigger

### Module 2 — Email Triage & Classification

- Connects to Gmail via OAuth 2.0 (read-only + compose scopes)
- Reads inbox messages from the last 48 hours
- Classifies each email into one of 6 categories: `CLIENT` · `LEAD` · `DISTRIBUTOR` · `VENDOR` · `INTERNAL` · `NOISE`
- Matches sender email/domain against CRM entity database
- Extracts action items from email body text
- Generates draft replies for emails requiring response (saved to Gmail Drafts — **never sent automatically**)
- Two-tier classification: fast rule-based heuristics → Groq AI refinement for ambiguous cases

---

## Daily Workflow

ArcAgent executes 12 sequential tasks every morning at **07:00 local time**:

| Time | Task | Description |
|------|------|-------------|
| 07:00 | Email Scan | Scan inbox (last 48 hrs), classify by type |
| 07:01 | Contact Matching | Match senders to client/pipeline database |
| 07:02 | Lead Classification | Score new contacts with 4-factor model |
| 07:03 | Pipeline Update | Advance/flag pipeline stages based on signals |
| 07:04 | Client Process Check | Calculate days-in-step, flag overdue items |
| 07:05 | Tier Re-scoring | Re-score all clients on 4 factors (0–12 scale) |
| 07:06 | Dormant Check | Flag clients/leads with no contact in 14+ days |
| 07:07 | Draft Audit | Label drafts: Send / Hold / Delete / Needs Review |
| 07:08 | E-Commerce Monitor | Run price & stock scraper across all listings |
| 07:09 | Calendar Prep | Generate pre-meeting briefs for next 7 days |
| 07:10 | Data Sync | Update master Google Sheet with all records |
| 07:11 | Digest Delivery | Send daily email digest + push ClickUp tasks |

### Daily Outputs

| Deliverable | Format | Recipient |
|-------------|--------|-----------|
| Daily Email Digest | HTML email, color-coded by priority | Operations Lead |
| Team Task Digest | HTML email, role-filtered tasks | Team Members |
| Google Sheet Update | Master tracking sheet (Pipeline · Clients · E-Commerce) | Operations Team |
| ClickUp Task Push | Auto-created tasks with assignee + priority | Daily Ops List |

---

## Tech Stack

| Layer | Technology | Purpose |
|-------|-----------|---------|
| **Backend** | Python 3.12 · FastAPI · Pydantic | REST API, request validation, settings management |
| **Frontend** | Next.js 15 · React 19 | Operations dashboard |
| **AI Inference** | Groq API (Llama 3.3 70B) | Product extraction, email classification, draft generation |
| **Web Scraping** | Crawl4AI · httpx | Headless browser automation, sitemap discovery |
| **Database** | SQLite (WAL mode) | Local development; production migration to managed DB |
| **Scheduling** | APScheduler | Cron-based task scheduling |
| **Email** | Gmail API (OAuth 2.0) | Inbox reading, draft creation |
| **Integrations** | Google Sheets · Calendar · Drive · ClickUp APIs | Data sync, calendar briefs, document storage, task management |
| **Hosting** | Oracle Cloud Free Tier / DigitalOcean | Production deployment |
| **Auth** | Firebase (Module 1) | Secure access control for scraper tool |

---

## Project Structure

```
ArcAgent/
├── main.py                      # FastAPI application entry point, API routes (Module 1), scheduler
├── worker.py                    # Subprocess worker for crawling & extraction (crash isolation)
├── requirements.txt             # Python dependencies
├── .env.example                 # Environment variable template (copy to .env)
├── sitecustomize.py             # Windows asyncio event loop configuration
│
├── backend/                     # Core backend package
│   ├── __init__.py
│   ├── settings.py              # Centralized Pydantic settings with env var loading
│   ├── db.py                    # Data access layer — Module 1 (assets, products, runs, usage)
│   ├── extractor.py             # AI-powered product data extraction engine
│   ├── logging_utils.py         # Structured JSON logging
│   ├── module2_api.py           # Module 2 REST API routes (/api/email/*)
│   ├── module2_service.py       # Module 2 business logic (triage, Gmail sync, classification)
│   └── module2_store.py         # Module 2 data access (email messages, drafts, CRM entities)
│
├── frontend/                    # Lightweight backend landing page
│   └── index.html               # Redirects to Next.js dashboard
│
├── web/                         # Next.js operations dashboard
│   ├── app/
│   │   ├── layout.jsx           # Root layout
│   │   ├── page.jsx             # Dashboard page
│   │   └── globals.css          # Global styles
│   ├── package.json
│   └── next.config.js
│
└── tests/                       # Test suite
    ├── test_db.py               # Database layer tests
    ├── test_main.py             # API endpoint tests
    ├── test_settings.py         # Settings validation tests
    └── test_worker.py           # Worker process tests
```

---

## Getting Started

### Prerequisites

- Python 3.12+
- Node.js 18+ (for the dashboard)
- A [Groq API key](https://console.groq.com) (free tier available)

### Installation

```bash
# Clone the repository
git clone <repo-url> && cd ArcAgent

# Set up Python environment
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # macOS/Linux

# Install dependencies
pip install -r requirements.txt

# Configure environment
copy .env.example .env
# Edit .env with your API keys

# Install dashboard dependencies
cd web && npm install && cd ..
```

### Running Locally

```bash
# Start the backend (port 8000)
python main.py

# In a separate terminal — start the dashboard (port 3000)
cd web && npm run dev
```

The API will be available at `http://localhost:8000` and the dashboard at `http://localhost:3000`.

### Running Tests

```bash
python -m pytest tests/ -v
```

---

## Deployment

### Production Strategy

| Component | Target | Cost |
|-----------|--------|------|
| Backend + Worker | Oracle Cloud Free Tier (preferred) | $0/month |
| Backend + Worker (fallback) | DigitalOcean Droplet | $24/month |
| AI Inference | Groq API (free tier) | $0 (usage-based beyond free tier) |
| Google APIs | Gmail, Sheets, Calendar, Drive | Free |
| Task Management | ClickUp API | Free (existing plan) |

### Scheduling

The daily 7 AM automation can be triggered via:
- **Server cron job** — `crontab` on the deployment server
- **Google Apps Script** — Trigger from the master Google Sheet
- **APScheduler** — Built into the FastAPI application (used for Module 1 currently)

---

## Roadmap

| Phase | Timeline | Deliverables |
|-------|----------|-------------|
| **Phase 1** — Infrastructure | Week 1 | Google Cloud project, API credentials, Oracle Cloud setup |
| **Phase 2** — Data Setup | Week 1 | Master Google Sheet (Pipeline · Clients · E-Commerce tabs) |
| **Phase 3** — Module 1 Deploy | Weeks 1–2 | E-commerce scraper deployed, cron scheduled, 3-day validation |
| **Phase 4** — Core Agent Build | Weeks 2–4 | Modules 2–4 (Email, Pipeline, Lead Classification), daily deliverables |
| **Phase 5** — Full Automation | Weeks 4–6 | Modules 5–6 (Meeting Briefs, Deliverables), 5-day parallel run, go-live |

---

## Client Tier System

ArcAgent automatically scores and classifies clients into tiers using a 4-factor model:

| Tier | Label | Timeline | Focus |
|------|-------|----------|-------|
| 1 | **LAUNCH** | 0–90 days | Compliance, regulatory, brand setup |
| 2 | **BUILD** | 3–6 months | E-commerce, distributor placement, marketplace setup |
| 3 | **SCALE** | 6–18 months | Premium retail, specialty stores, food service |
| 4 | **EXPAND** | 18+ months | National chains, large retail, product line extension |

Scoring is based on: time in program, steps completed, revenue/deal activity, and contact frequency (30-day window). Clients are re-scored daily, and tier changes trigger immediate alerts to the operations team.

---

## Security & Access Control

- **No automatic outbound emails** — All drafts require human approval before sending
- **OAuth 2.0** for all Google API access (Gmail, Calendar, Sheets, Drive)
- **API keys** stored in environment variables, never committed to version control
- **Firebase Auth** for Module 1 scraper access control
- **Rate limiting** — Configurable per-minute and daily caps on AI API calls

---

<p align="center"><em>ArcAgent — Built for operational excellence.</em></p>
