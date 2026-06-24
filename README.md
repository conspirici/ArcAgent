# ArcAgent — AI Client Review Agent

ArcAgent is a modular AI-driven operations assistant that automates daily account and pipeline management for consulting and distribution teams. It performs structured daily checks, triages incoming communications, monitors ecommerce listings, and prepares prioritized tasks and briefings for the operations team.

Why this project matters

- Replaces repetitive daily triage with reliable automation, saving time and reducing human error.
- Combines web monitoring, email classification, and CRM-style pipeline tracking into a single, auditable flow.
- Designed for enterprise integration (Google Workspace, ClickUp, Sheets, Drive) and incremental deployment.

Key capabilities

- Daily ops workflow (12 tasks): email scan, contact matching, lead classification, pipeline updates, client step checks, tier rescoring, dormant detection, draft audits, ecommerce checks, meeting prep, data sync, and digest delivery.
- E-commerce price & stock monitoring with change detection and alerting (Module 1: implemented).
- Email triage and draft generation (Module 2: planned) that only saves drafts for human approval.
- Pipeline and client-process tracker with automated step transitions and overdue alerts (Module 3: planned).
- Lead classification and scoring using a 4-factor model to prioritize outreach (Module 4: planned).
- Meeting brief generator and deliverable templates to accelerate client work (Modules 5–6: planned).

Architecture (high level)

- Backend: Python modules under `backend/` implement extraction, scoring, and service logic.
- Frontend: lightweight UI in `frontend/` for demo/visualization (`index.html`).
- Storage: local `arcagent.sqlite3` for development; production deployments should use a managed DB or cloud storage.
- Integrations: Google APIs (Gmail, Sheets, Calendar, Drive), ClickUp API, Groq/Groq-like extractors, and optional cloud hosting for scrapers.

What’s implemented now

- Module 1 — E-Commerce Price & Stock Monitor: production-ready extraction logic and change detection.
- Core backend scaffolding and extraction utilities in `backend/`.

