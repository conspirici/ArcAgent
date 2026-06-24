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

Impressive design highlights (for stakeholders)

- Modular by design: each functional area is an independent module, enabling staged delivery and safe iteration.
- Enterprise-ready integrations: built to connect with Gmail/Google Workspace, ClickUp, and Google Sheets for immediate operational value.
- Safety-first automation: drafts and critical actions require human approval; automated alerts target only high-confidence items.

How to demo quickly

1. Show Module 1 output and change-detection logs (backend extractor runs).
2. Open `frontend/index.html` for a simple visualization of extracted items.
3. Walk through the SOP: show the 12-task morning workflow and explain how Modules 2–6 will slot in.

Next steps and roadmap

1. Build and test Module 2 (Email Triage & Classification).
2. Implement Module 3 (Pipeline & Client Process Tracker) and auto-sync to Sheets/ClickUp.
3. Harden deployment (move DB out of repo, configure cloud hosting for scrapers, and add monitoring).

Contact and ownership

- Lead developer: (you) — this repository contains requirements, code, and the starting implementation for Module 1.
- For demos or deeper technical tours, run Module 1 locally and present the daily workflow from the SOP.

Notes on repository hygiene

- `.gitignore` now ignores temp folders, logs, local DBs, and `tests/` per project policy. Sensitive files like `.env` must not be committed.

---

If you want, I will commit this README update now and push a short demo checklist to the repo. Otherwise I can adjust tone/length to match your preferred audience (executive vs technical). 
