# ArcAgent — Enterprise AI Operations Platform

> Modular AI-powered operations assistant that automates daily account management, email triage, pipeline tracking, and autonomous e-commerce extraction using a swarm-based AI architecture.

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-15-000000?logo=next.js&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-336791?logo=postgresql&logoColor=white)
![License](https://img.shields.io/badge/License-Proprietary-red)

---

## Overview

ArcAgent is a full-stack, AI-native operating system designed to replace repetitive daily triage and monitoring work with structured, reliable automation.

At its core, ArcAgent uses a **multi-agent swarm architecture** (`ai_engine`) to autonomously navigate, reason about, and extract data from the web, while a robust **FastAPI & PostgreSQL** backend manages state, and a modern **Next.js** dashboard provides human-in-the-loop oversight.

### Key Features
- **Autonomous Swarm Extraction** — Multi-agent system that autonomously discovers, navigates, and extracts structured product/competitor data without brittle DOM selectors.
- **AI Email Triage** — Reads, classifies, and drafts responses to inbound emails based on priority and context, pausing for human approval.
- **Enterprise-Grade Stack** — Fully migrated to PostgreSQL with Alembic migrations, dropping legacy SQLite constraints.
- **Human-in-the-Loop Dashboard** — Clean, Miller/Hick's Law optimized UI for reviewing AI drafts and actions before they are executed.

---

## System Architecture

The codebase has been meticulously structured into a multi-package, enterprise-ready repository:

```text
ArcAgent/
├── ai_engine/          # Autonomous AI Swarm Framework
│   ├── ai_control_plane/  # Goal management and high-level planning
│   ├── ai_workers/        # Specialized execution sub-agents
│   ├── contracts/         # Strongly-typed schemas (Pydantic)
│   ├── llm/               # Inference routing and cost tracking
│   └── persistence/       # Redis/Postgres state management
├── backend/            # FastAPI REST API
│   ├── models.py          # SQLAlchemy ORM definitions
│   ├── db.py              # PostgreSQL connection & pooling
│   └── *_api.py           # API route handlers
├── web/                # Next.js Frontend App
│   ├── app/               # App Router pages and layouts
│   └── components/        # Reusable UI components
├── db/                 # Alembic database migrations
├── config/             # Secure credentials (gitignored)
└── docs/               # System documentation (SRS, SDD)
```

### The Tech Stack

| Layer | Technology | Purpose |
|-------|-----------|---------|
| **Frontend** | Next.js 15, React 19, Tailwind CSS | High-performance, clean UI for human-in-the-loop oversight. |
| **Backend API** | FastAPI, Pydantic | Asynchronous REST layer, data validation, background task scheduling. |
| **Database** | PostgreSQL, SQLAlchemy, Alembic | ACID-compliant relational data storage and schema migrations. |
| **AI Engine** | Swarm Architecture, asyncio | Asynchronous multi-agent control plane for complex reasoning tasks. |
| **Inference** | Groq API, Llama 3.3 70B | High-speed LLM inference for classification, drafting, and extraction. |

---

## Modules

ArcAgent is built around distinct operational modules, designed to be deployed and scaled independently.

| # | Module | Status | Description |
|---|--------|--------|-------------|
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
pip install -r requirements.txt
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

### 4. Configurations
Ensure all OAuth credentials, Firebase service accounts, and API keys are properly placed in the `config/` directory as specified in `.env.example`.
