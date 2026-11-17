# Module 3 — Implementation Status & Completion Plan

Companion to `docs/SRS_Operations_AI_Agent.txt` and `docs/SDD_Operations_AI_Agent.txt`.
Produced by auditing the actual code against those two documents on 2026-09-18. File:line references are accurate as of that date — re-verify before acting on any of them if this doc is stale.

## Summary

Module 3 (Pipeline & Client Process Tracker) is substantially more implemented than `docs/ARCHITECTURE.md`'s "in progress" label suggests, but has real bugs, an undocumented third integration (Trello), no config-driven thresholds, and depends on Module 4 (New Lead Classification) and a Tier Scorer that don't exist at all. Module 2 → Module 3 communication is real for activity-tracking but does not close the loop the SRS describes for new-contact intake.

## What's implemented and correct

| Requirement | Where | Notes |
|---|---|---|
| FR-3.1/3.2 — stage field + `date_entered_status` | `backend/models.py` `Lead`, `backend/setup_api.py` | |
| FR-3.3 — 14-day stall + activity reset | `backend/clickup_service.py:192-209`, written from `backend/module2_store.py:161` | Real cross-module link — see below |
| FR-3.4/3.5/3.6 — New Referral / Proposal Sent / Negotiation timers | `backend/clickup_service.py:144-190` | |
| FR-3.7 — Closed-Won → Client at Step 0, Tier 1 | `backend/setup_api.py:278-299` | |
| FR-3.8 — loss reason + 90-day reactivation reminder | `backend/setup_api.py`, `backend/clickup_service.py:211-224` | |
| FR-3.9/3.10 — exactly one active step per client | `backend/models.py` `Client`, `backend/setup_api.py` | |
| FR-3.11 — per-step overdue thresholds | `backend/clickup_service.py` `STEP_THRESHOLDS` | Logic correct, wrong location — hard-coded, not config (see Bugs) |
| FR-3.12 — gate entry into Expansion until Steps 1–5 complete | `backend/setup_api.py:323-339` | |
| FR-3.14 — Paused status + 60-day check-in, suppressed from reports | `backend/setup_api.py`, `backend/clickup_service.py:252-269` | |
| FR-3.15 — push Pipeline/Clients to Google Sheet | `backend/google_sheets_service.py` | |
| FR-3.16 — ClickUp task dedup | `backend/clickup_service.py:59-105` | Dedup by task name, matches FR-3.16 intent |
| UI | `web/app/pipeline/page.jsx`, `web/app/setup/page.jsx` | Functional CRUD + stage/step transitions, CSV import |

## Bugs / half-wired pieces

1. **FR-3.5's auto-drafted follow-up is dead code.**
   `backend/clickup_service.py:310-316` constructs `EmailDraft(to_address=..., source=...)`. Neither column exists on `EmailDraft` (`backend/models.py:228`), and `message_id` is `nullable=False` there but isn't passed. The call raises every time; it's caught by a local `try/except` in `_queue_follow_up_draft` and silently swallowed, so **no follow-up draft is ever created**, with no visible error.
   Fix isn't a simple field rename: `EmailDraft` models a *reply to an existing inbound `EmailMessage`* (see the correct usage at `backend/module2_store.py:537-543`). Module 3 needs to either (a) create a synthetic `EmailMessage` row first (source tagged, e.g. `module3_auto`) and then a normal `EmailDraft` against it — zero schema change, respects the existing invariant — or (b) loosen `EmailDraft.message_id` to nullable and add `to_address`/`source` columns for drafts with no originating message. Prefer (a).

2. **Thresholds are hard-coded Python constants**, not the `thresholds` config table the SDD specifies (SDD §4, and SDD §9 risk table: *"Overdue thresholds hard-coded during Module 3 build... Enforce the `thresholds` config table from day one; reject PRs that hard-code a day count"*). Currently: `STEP_THRESHOLDS`, `LEAD_STALL_DAYS`, `NEW_REFERRAL_HOURS`, `PROPOSAL_SENT_DAYS`, `NEGOTIATION_DAYS` all live as constants in `backend/clickup_service.py`. Any ops change to a window requires a code deploy — violates NFR 6.4.

3. **Trello is a third, undocumented integration.** `backend/setup_api.py` calls `trello_service.sync_lead_to_trello` / `sync_client_to_trello` on every stage/step PATCH (`backend/trello_service.py`). Neither the SRS nor the SDD mention Trello anywhere — the spec calls for ClickUp (task push) + Google Sheets (tracker) only, both of which exist separately in `clickup_service.py`/`google_sheets_service.py` and only run from the daily Celery task, not on every PATCH. This is a real product-scope divergence, not a naming issue.

4. **Missing tables from SDD §4**: no `proposals`, `deliverables`, `meetings`, or `alerts` tables exist. Every alert the SRS models as an `alerts` row is instead a fire-and-forget ClickUp API call with no DB record — no audit trail, no `resolved_at`, violates NFR 6.5 (auditability).

5. **`Client.tier_score` is never (re)computed.** Set to `0` once at Closed-Won conversion (`backend/setup_api.py:288,433`) and never touched again — there is no Tier Scorer anywhere in the repo (grepped for `tier_score`, `TierScorer`, `steps_completed_pts` — no hits besides the field declaration and that one write).

6. **Orchestration implements 2 of the SDD's 12 daily tasks.** `backend/tasks.py::run_daily_orchestration` only runs ClickUp sync + Sheets sync. The other ten (email scan, contact matching, new-lead classification, pipeline stage update from replies, tier re-scoring, dormant check, draft audit, calendar/meeting prep, digest delivery) are missing because most belong to Modules 4/5/6, which don't exist, and there is no digest-email delivery mechanism at all (only in-app `Notification` rows via `backend/notification_api.py`).

## Module 2 ↔ Module 3 communication: documented vs. real

**Real and correct:** `backend/module2_store.py::match_crm_entity()` (called from `backend/module2_service.py:724,996`) queries `Lead`/`Client` directly by sender email and, on a `Lead` match, stamps `last_activity_at = _now()` (`module2_store.py:161`). This is exactly the FR-3.3 "activity = email matched via Module 2" interface, correctly wired.

**Missing half of the loop:**
- The SRS assumes Module 2's classification also feeds **Module 4's new-contact detection** (SDD §3.2.2: "if ContactMatcher finds no existing record, LeadExtractor runs..."). Today, when `match_crm_entity` finds no match, it just returns `None` — nothing creates a `Lead`. A brand-new inbound contact never enters the pipeline automatically; someone must add them manually via `/setup`.
- Module 2 also has an older, separate classification path — `_bucket_by_heuristics` in `module2_service.py` (~lines 260-349), which tags emails `LEAD`/`CLIENT`/`VENDOR`/`NOISE` via keyword heuristics — that does **not** touch the `Lead`/`Client` tables at all and is unrelated to `match_crm_entity`. Don't confuse the two when tracing "how Module 2 talks to Module 3."
- Nothing in Module 2 currently drives a **pipeline stage transition** (e.g., auto-advance Contacted → Qualified on a qualifying reply) — the SRS implies this via Module 4, but it isn't built.

## Completion Plan

### Phase A — fix what's silently broken (small, no schema risk)
1. Fix `_queue_follow_up_draft` (`backend/clickup_service.py`): create a synthetic `EmailMessage` first, then a normal `EmailDraft` reply against it, instead of passing nonexistent fields.
2. Add a `thresholds` table (Alembic migration, seeded with today's constants) and read it once per orchestration run instead of hard-coding `STEP_THRESHOLDS` / `LEAD_STALL_DAYS` / `NEW_REFERRAL_HOURS` / `PROPOSAL_SENT_DAYS` / `NEGOTIATION_DAYS` in `clickup_service.py`.
3. Decide Trello's fate: either document it as a deliberate deviation (update `docs/ARCHITECTURE.md` + SRS §5) or remove `trello_service.py` calls from `setup_api.py` in favor of the spec'd ClickUp-only sync, since running both is redundant and undocumented.

### Phase B — close the Module 2 seam
4. On a `match_crm_entity` miss, trigger a minimal Module 4 stub: create a `Lead` (`stage=Contacted` if reply-to-outreach else `New Referral`, per FR-4.4) using the thread context already available in `record` inside `module2_service.py`.
5. Add a shared `TierScorer` (SDD §3.5) as `backend/tier_scoring.py`, called from (a) the new lead-creation path above and (b) a new daily orchestration task that re-scores every active `Client` and raises the FR-T.2 tier-change alert when `tier` changes.

### Phase C — data model completion
6. Add an `alerts` table; have `clickup_service.sync_overdue_tasks` write a row (`clickup_task_id`, `raised_at`, `resolved_at`) instead of relying solely on a live ClickUp API call for dedup/audit state.
7. Add `proposals` and `deliverables` tables now (even though Modules 5/6 aren't built yet) — `deliverables.step`/`drive_link` is the hand-off point Module 6 will eventually need, and `proposals` gives FR-3.5/3.6 a more precise anchor than `date_entered_status`.

### Phase D — orchestration
8. Expand `run_daily_orchestration` to explicitly enumerate all 12 SDD §5 tasks, even where a task is a logged no-op stub for now (e.g., "digest delivery") — makes the fail-soft-per-task contract (FR-O.2) explicit and testable rather than implicit in two try/excepts.

## Suggested next milestone

Phases A and B are the highest-leverage next step: they fix real bugs and make Module 3 behave the way the SRS describes without waiting on Modules 4–6 to be fully built. Phases C and D are schema/orchestration scaffolding that unblock Modules 5 and 6 later but aren't blocking Module 3 correctness today.
