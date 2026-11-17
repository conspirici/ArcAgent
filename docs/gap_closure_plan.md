# Gap Closure Plan: SDD/SRS Compliance Gaps Fixable by Code

**Status as of 2026-09-19: Phases 1, 2, 3, and 4 (Path A) are done. Phase 5
(test suite) is done — see `tests/`.** This file is kept as the historical
record of the audit and design decisions; nothing below describes
outstanding work except where marked.

Companion to `docs/SRS_Operations_AI_Agent.txt`, `docs/SDD_Operations_AI_Agent.txt`, and
`docs/orchestration_completion_plan.md` (already implemented — see that file's
own history, not re-litigated here). Written after a full audit of the repo
against the SRS/SDD's functional requirements and data model. Covers every
gap found that is closable with code changes to this repo; gaps that require
external credentials, live API access, or manual end-to-end testing are
listed in §6 as explicitly out of scope for this plan (they're deployment
steps, not coding work).

Read `docs/ARCHITECTURE.md` first for repo layout/commands.

## 1. Audit summary (what's missing)

Everything else the SRS/SDD specify — Modules 1, 2, 4, 5, 6, and the
orchestration layer (FR-O.1–O.4) — is implemented and wired. Three real gaps
remain, plus two hygiene items:

1. **SDD §5 task #4, "Pipeline stage update from reply/no-reply signals,"
   doesn't exist.** `backend/tasks.py`'s `run_daily_orchestration` labels
   this `"handled_by_clickup_task"` (`tasks.py:121`), but
   `clickup_service.sync_overdue_tasks` only *flags* stalled/overdue leads —
   nothing in the codebase ever changes `Lead.pipeline_stage` except a human
   calling `PATCH /api/setup/contacts/{id}/stage` (`setup_api.py:245`). A
   `New Referral` lead that gets a reply sits in `New Referral` forever
   unless someone manually moves it.
2. **The `proposals` table (SDD §4, "Written By: Module 3") is dead.**
   `Proposal` exists in `backend/models.py:172` with a migration
   (`3c8e5a0f2d91_add_alerts_proposals_deliverables.py`), but nothing
   anywhere constructs a `Proposal(...)` row. FR-3.5/3.6 ("Proposal Sent"
   follow-up, "Negotiation" stall) both anchor off `Lead.date_entered_status`
   instead, which works for the alert rules but leaves the dedicated table
   the SDD's own data model calls for permanently empty.
3. **SDD §6's integration table explicitly assigns Modules 3–6 to the Claude
   API** ("Used for classification, scoring rationale, drafting, and brief
   composition") **and restricts Groq to "only where Modules 1–2 already use
   it; not introduced for Modules 3–6"** (`SDD_Operations_AI_Agent.txt:177-182`).
   In the actual code, `lead_extractor.py` (Module 4) and
   `meeting_brief.py`'s talking-points/notes generation (Module 5) both use
   Groq — each with a code comment explicitly citing this as a deliberate
   precedent (`lead_extractor.py:9`, `meeting_brief.py:5-6`), never
   reconciled against the SDD's own integration table. `grep -rln
   "anthropic\|Anthropic"` across the repo returns nothing — there is no
   Claude API usage anywhere, despite `requirements.txt`/settings having no
   `anthropic` dependency at all.
4. **`.env.example` never documents `CLICKUP_API_KEY`/`CLICKUP_LIST_ID`**,
   even though `settings.py:34-35` reads them and most of Module 3's
   alerting (`sync_overdue_tasks`, `check_dormant_clients`, `audit_stale_drafts`)
   silently degrades to Alert-row-only mode without them.
5. **No test suite anywhere** — `requirements.txt` lists `pytest` but zero
   `test_*.py`/`*_test.py` files exist outside `venv`/`.venv`. None of the
   deterministic business logic (tier scoring, alert dedup, stage rules,
   digest labeling) has any automated coverage.

Not gaps, deliberately excluded from this plan: orphaned WIP code
(`generic_api.py`, `agent_api.py`, dead frontend tabs, the broken
`login/page.jsx`) predates the SRS/SDD and isn't required by either spec —
see docs/ARCHITECTURE.md, which already documents these as intentionally unwired. Also
excluded: anything needing a live external API call or a real DB to verify
(§6).

## 2. Design decisions

1. **Stage auto-advance is scoped to exactly one transition: `New Referral`
   → `Contacted`, triggered by `Lead.last_activity_at` moving past
   `Lead.date_entered_status`.** This is the only transition the SRS
   actually specifies a machine-checkable signal for — FR-3.4 defines "no
   action taken" for `New Referral` in terms of elapsed time, and
   `module2_store.match_crm_entity` (`module2_store.py:157-163`) already
   resets `last_activity_at` every time an inbound email matches an existing
   lead, which is the "reply signal" SDD task #4 names. Every other
   transition (`Contacted → Qualified`, `Qualified → Proposal Sent`, etc.)
   requires a judgment call (fit, budget, a proposal actually being sent)
   that no FR defines a rule for and that the codebase already treats as an
   explicit human action via the `/stage` endpoint — inventing an inference
   rule for those would be scope creep, not gap-closing. `Referral/Sourcing`
   is out of this rule's scope too: no FR defines when it promotes to `New
   Referral`, and nothing in the codebase creates leads at `Referral/Sourcing`
   in the first place (`lead_intake.py` only ever creates at `New Referral`
   or `Contacted`).
2. **The new stage-advance function lives in `clickup_service.py`**, the
   same file that already owns every other Module 3 stage/alert rule
   (FR-3.3–3.8), per the precedent Design decision #4 of
   `orchestration_completion_plan.md` already established for
   `check_dormant_clients`.
3. **It runs *before* `sync_overdue_tasks` in the daily sequence**, matching
   the SDD's task #4-before-#5 ordering, and so that a lead promoted out of
   `New Referral` this run doesn't also get a stale `new_referral_stalled`
   alert in the same run (its `date_entered_status` resets on promotion,
   same as the human-driven `/stage` endpoint already does).
4. **Proposal rows are written at the three points in `setup_api.py`'s
   `update_stage` that already exist and map cleanly onto the table's
   columns** — no new endpoint, no new trigger mechanism:
   - Entering `Proposal Sent` → create a `Proposal` row (`sent_at=now`,
     `status="SENT"`), unless one is already open for this lead (a lead can
     cycle back into `Proposal Sent` after `Negotiation`; don't duplicate).
   - Moving to `Closed-Won` → set the lead's open `Proposal.signed_at=now`,
     `status="SIGNED"`.
   - Moving to `Closed-Lost` → set the lead's open `Proposal.status="LOST"`
     (no `signed_at`).
   `proposal_number` is left null — no FR defines a numbering scheme, and
   inventing one isn't this plan's call to make.
5. **The Groq-vs-Claude divergence is a decision, not a default** — see
   Phase 4. Migrating Modules 4/5's LLM calls to the Claude API is a
   behavior change to code that already works and has no test coverage to
   catch a regression (gap #5 partially mitigates this once Phase 3 lands).
   The alternative — updating the SDD's integration table to document Groq
   as the actual, deliberately-chosen provider for Modules 3–6 too — is a
   one-paragraph doc edit with zero code risk. Both close the gap (spec and
   code no longer disagree); they are not equally cheap or equally safe.
   This plan default-recommends the doc-sync path and holds the migration
   as the alternative, explicitly for the user to pick — see Phase 4.
6. **Test coverage in this plan is scoped to pure business logic that
   doesn't need network access** — `tier_scoring`, the new stage-advance
   rule, `clickup_service`'s alert dedup semantics, and `digest_service`'s
   labeling. **Revised 2026-09-19: runs against a real PostgreSQL database,
   not SQLite** — this project has one and only one database engine, and
   tests are no exception. A dedicated `arcagent_test` database is
   provisioned on the same Postgres server the app already uses; each test
   runs inside a transaction + SAVEPOINT that's rolled back afterward, so
   the suite gets full Postgres semantics with no persisted state and no
   risk to real data (see `tests/conftest.py`). Not a goal of this plan:
   integration tests against Gmail/ClickUp/Drive/Sheets (those need live
   credentials — out of scope per §6) or frontend tests (no test runner
   configured for `web/` at all; a separate decision).

## 3. Phase 1 — Pipeline stage auto-advance (SDD §5 task #4)

New function, `backend/clickup_service.py::advance_stage_from_activity(db_session=None) -> dict`
(same file as the other Module 3 stage rules):

```python
def advance_stage_from_activity(db_session=None) -> dict:
    """
    SDD §5 task #4: advances a lead out of New Referral once a reply signal
    arrives (Design decision #1) — the one stage transition the SRS defines
    a machine-checkable rule for. Every other transition stays human-driven
    via PATCH /api/setup/contacts/{id}/stage.
    """
    from backend.models import Lead

    close_session = db_session is None
    if close_session:
        from backend.db import get_session
        db_session = next(get_session())

    try:
        candidates = db_session.query(Lead).filter(Lead.pipeline_stage == "New Referral").all()
        advanced = 0
        for lead in candidates:
            if lead.last_activity_at and lead.date_entered_status and lead.last_activity_at > lead.date_entered_status:
                lead.pipeline_stage = "Contacted"
                lead.date_entered_status = lead.last_activity_at
                advanced += 1
        db_session.commit()
        return {"leads_advanced": advanced}
    except Exception as exc:
        db_session.rollback()
        logger.error("Stage auto-advance failed: %s", exc, exc_info=True)
        return {"error": str(exc)}
    finally:
        if close_session:
            db_session.close()
```

Wire into `tasks.py`, replacing the `pipeline_stage_update` stub
(`tasks.py:121`) and running immediately before the existing `clickup`
task:

```python
from backend.clickup_service import advance_stage_from_activity
run_task("pipeline_stage_update", advance_stage_from_activity)

from backend.clickup_service import sync_overdue_tasks
run_task("clickup", sync_overdue_tasks)
results["client_process_check"] = {"status": "handled_by_clickup_task"}
```

(`client_process_check` keeps its existing "folded into clickup" label —
that part of the fold was always accurate, only `pipeline_stage_update`
wasn't.)

## 4. Phase 2 — `proposals` table wiring (SDD §4)

Edit `backend/setup_api.py::update_stage` (currently lines 245-297).
Add `Proposal` to the model import at the top of the file. Insert after the
existing `lead.pipeline_stage = body.stage` / `date_entered_status` update,
before the Closed-Won client-conversion block:

```python
from backend.models import Proposal  # add to existing models import

# ... inside update_stage, after lead.date_entered_status = _now():

if body.stage == "Proposal Sent":
    open_proposal = (
        db.query(Proposal)
        .filter(Proposal.lead_id == lead.id, Proposal.status == "SENT")
        .first()
    )
    if not open_proposal:
        db.add(Proposal(lead_id=lead.id, sent_at=_now(), status="SENT"))

elif body.stage == "Closed-Won":
    open_proposal = (
        db.query(Proposal)
        .filter(Proposal.lead_id == lead.id, Proposal.status == "SENT")
        .order_by(Proposal.sent_at.desc())
        .first()
    )
    if open_proposal:
        open_proposal.signed_at = _now()
        open_proposal.status = "SIGNED"

elif body.stage == "Closed-Lost":
    open_proposal = (
        db.query(Proposal)
        .filter(Proposal.lead_id == lead.id, Proposal.status == "SENT")
        .order_by(Proposal.sent_at.desc())
        .first()
    )
    if open_proposal:
        open_proposal.status = "LOST"
```

Commit alongside the existing `db.commit()` in that handler (don't add a
second commit — fold into the one that's already there before
`db.refresh(lead)`). No migration needed — the table already exists.

Optional, small: expose `GET /api/setup/contacts/{contact_id}/proposals`
mirroring the existing `/meetings` and `/deliverables` read-only endpoints
(`setup_api.py:376-431`) — not required by any FR, but the table is useless
to the frontend without a way to read it back. Add only if picked up in the
same pass as the write side, to avoid a table with writes but no reads.

## 5. Phase 3 — `.env.example` hygiene

Add to `.env.example`, in a new section (mirrors the existing
`# ─── Module N ───` header style):

```
# ─── ClickUp API (Module 3 — task push, FR-3.16) ─────────────────────────────
# CLICKUP_API_KEY=your_clickup_personal_api_token
# CLICKUP_LIST_ID=your_clickup_list_id
# Without these, Module 3's alert rules (stall/overdue/dormant/draft-audit)
# still write Alert rows and appear in the daily digest — they just skip
# creating a ClickUp task.
```

Place it near the existing `# ─── Google Workspace APIs (Modules 3–6) ───`
block (`.env.example:33`), since both are Module 3+ integration config.

## 6. Phase 4 — Claude vs. Groq for Modules 3–6 [RESOLVED 2026-09-19: Path A]

Two closure paths, pick one before implementing:

**Path A — doc sync (recommended default).** Edit
`docs/SDD_Operations_AI_Agent.txt`'s integration table (around line 177-182)
to read "Groq API — used across Modules 1–6; Claude API not currently
integrated" (or equivalent), and add a one-line note to
`docs/module4_dev_plan.md` / `docs/module5_dev_plan.md` pointing at the SDD
as now-reconciled rather than diverged. Zero code risk, closes the
inconsistency in an afternoon.

**Path B — migrate.** Add `anthropic` to `requirements.txt`; introduce
`ANTHROPIC_API_KEY` to `settings.py`/`.env.example`; replace the Groq client
construction in `lead_extractor.py` (extraction/classification call) and
`meeting_brief.py` (`_generate_talking_points`, and the notes-extraction
call around `meeting_brief.py:202-227`) with Anthropic Messages API calls,
keeping each function's existing fail-soft/retry contract (both already
degrade gracefully on quota/API failure — preserve that, don't regress it).
Module 2's own Groq usage (triage, drafting) is explicitly out of scope per
the SDD's own line ("Groq... reused from Modules 1–2") — leave it alone.
This is real, tested-by-hand-only surgery on working code; do it only after
Phase 5's test coverage exists for whatever it touches, so a provider swap
has something other than manual inspection to catch a regression.

## 7. Phase 5 — Core unit test suite [IMPLEMENTED — see `tests/`]

`tests/` at repo root, `pytest` (already a dependency). No network calls —
every external call (ClickUp, Gmail) is mocked — but a real PostgreSQL
database is required (this project has exactly one database engine; see
Design decision #6). `tests/conftest.py` provisions a dedicated
`arcagent_test` database on the same Postgres server `DATABASE_URL` points
at, and gives each test a connection wrapped in a transaction + SAVEPOINT
that's rolled back afterward — full Postgres semantics, zero persisted
state, zero risk to real data. Run with `python -m pytest tests/ -v`
(requires Postgres reachable, e.g. `docker compose up`).

Target modules, in priority order (each is pure logic + a session, no
external call):

1. `tests/test_tier_scoring.py` — `score()`/`tier_for_score()` boundary
   values (score 3/4, 6/7, 9/10), `is_highest_priority()` for tier-4 and
   Expansion-step clients.
2. `tests/test_stage_advance.py` — Phase 1's `advance_stage_from_activity`:
   a `New Referral` lead with `last_activity_at > date_entered_status`
   advances; one with no activity, or activity *before* entering the stage
   (stale), does not.
3. `tests/test_alert_dedup.py` — `clickup_service._sync_alert`/`_resolve_open_alert`
   against a fake/no-op `_create_task` (monkeypatch `httpx.post` or pass
   `api_key=None, list_id=None` paths that skip the HTTP call entirely):
   condition-met-first-time creates one Alert row; condition-met-again is a
   no-op; condition-clears resolves it.
4. `tests/test_draft_audit.py` — `module2_service.audit_stale_drafts`'s
   label rule table (NOISE/VENDOR → DELETE, confidence≥0.85 → SEND,
   confidence<0.5/None → REVIEW, else HOLD) against an in-memory session
   with a hand-built `EmailMessage`/`EmailDraft` pair per case.
5. `tests/test_digest_labeling.py` — `digest_service._label_alert`'s
   is_urgent logic for CLIENT (tier-4/Expansion), LEAD
   (`new_referral_stalled` only), and EMAIL_DRAFT (never urgent) cases.

Not in scope: `sync_overdue_tasks`/`check_dormant_clients`/`rescore_all_clients`
end-to-end (they're straightforward compositions of the above, already
covered piecewise; a full end-to-end test needs realistic multi-entity
fixtures that are better exercised by the manual staging walkthrough in §6
below) and anything touching Gmail/ClickUp/Drive/Sheets/Calendar directly.

## 8. Explicitly out of scope (not closable by code alone)

- Verifying any of Modules 1–6 against a **live** Gmail/ClickUp/Drive/Sheets/Calendar
  account — needs real credentials and a real run, not more code.
- OAuth re-consent for the Calendar scope Module 5 added
  (`main.py:501`) — a per-account, per-environment action.
- Standing up a real Postgres dev DB and running the full migration chain
  end-to-end — infrastructure, not code.
- Cleaning up orphaned WIP (`generic_api.py`, `agent_api.py`, dead frontend
  tabs, broken `login/page.jsx`) — not required by the SRS/SDD; a separate
  housekeeping decision, not a spec-compliance gap.
- Frontend test coverage — no test runner exists for `web/` today; adding
  one is a separate scoping decision from backend gap-closure.

## 9. File-level summary

| File | Change |
|---|---|
| `backend/clickup_service.py` | new `advance_stage_from_activity()` |
| `backend/tasks.py` | `pipeline_stage_update` stub → real call, ordered before `clickup` |
| `backend/setup_api.py` | `update_stage` writes/updates `Proposal` rows on Proposal Sent / Closed-Won / Closed-Lost |
| `.env.example` | document `CLICKUP_API_KEY`/`CLICKUP_LIST_ID` |
| `docs/SDD_Operations_AI_Agent.txt` (Path A) **or** `requirements.txt`/`settings.py`/`.env.example`/`lead_extractor.py`/`meeting_brief.py` (Path B) | reconcile Claude-vs-Groq divergence — pick one path |
| `tests/conftest.py`, `tests/test_*.py` (new) | core business-logic unit coverage |

## 10. Suggested build order

1. **Phase 5 first, not last** — unlike the orchestration plan, here the
   test suite is cheap, has zero dependencies on the other phases, and
   immediately pays for itself: Phases 1/2 are new business logic that
   should be born with a test, and Phase 4 (if Path B is chosen) needs
   *something* to check the migration against. Standard build-order
   intuition (tests last) doesn't apply when the codebase currently has
   none at all.
2. **Phase 1** — small, isolated, and the most user-visible functional gap
   (leads silently stuck in `New Referral`).
3. **Phase 2** — small, isolated, no migration needed.
4. **Phase 3** — trivial, do it whenever.
5. **Phase 4** — decide the path first (this is the one phase this plan
   can't default-execute); if Path B, do it last, after Phase 5 exists to
   catch regressions in the functions being migrated.

Exit criteria: `advance_stage_from_activity` and the `Proposal` writes each
have a passing unit test; `run_daily_orchestration`'s `pipeline_stage_update`
result key stops reading `"handled_by_clickup_task"` and reports a real
`leads_advanced` count; `.env.example` documents every env var `settings.py`
reads; the SDD's integration table and the actual LLM provider used by
Modules 3–6 agree (whichever path was chosen).
