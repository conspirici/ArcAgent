# Orchestration Completion Plan: Digest Delivery, Priority Flagging, Audit Log, Dormant Check, Draft Audit

Companion to `docs/SRS_Operations_AI_Agent.txt` (FR-O.1–FR-O.4, §3.7 Reporting
Requirements) and `docs/SDD_Operations_AI_Agent.txt` (§5 Daily Orchestration
Sequence, §7 Non-Functional Design Notes). Closes the remaining gaps in the
SDD's 12-task daily orchestration contract that aren't owned by a numbered
module (5/6 are already built — see `docs/module5_dev_plan.md` /
`docs/module6_dev_plan.md`). Written so any agent — with no other context
than this file plus the repo — can implement any one phase independently.

Read `docs/ARCHITECTURE.md` first for repo layout/commands. Read
`docs/module3_status_and_plan.md` for the `Alert`/`thresholds` table
conventions this plan reuses throughout — every new check below is a
consumer of those two tables, not a new mechanism.

## 1. Current state (verified in code, 2026-09-18)

- `backend/tasks.py::run_daily_orchestration` explicitly stubs three of the
  SDD's 12 tasks as `"status": "not_implemented"`: `dormant_check` (line
  ~117), `draft_audit` (line ~120), `digest_delivery` (line ~194). This plan
  implements all three.
- **FR-O.4** ("flag Tier 4 clients and clients in Step 6 as highest priority
  in every output") is implemented **nowhere** — grepped for any tier/step
  priority override in `clickup_service.py`, `tier_scoring.py`,
  `notification_api.py`: no hits.
- **SDD §7**'s "every run writes a structured log row (start, end, per-task
  status)" is **not implemented** — `run_daily_orchestration` only calls
  Python `logger.info`/`logger.error`; there is no DB table recording a run,
  so NFR 6.5 ("every... change shall be timestamped and attributable to the
  run that produced it") has no run to attribute anything to. `models.py`
  has `Run` (Module 1 extraction runs) and `EmailTriageRun` (Module 2) as the
  precedent pattern — no equivalent for the daily orchestration run itself.
- `settings.super_admin_email` (`SUPER_ADMIN_EMAIL` env var) is **defined
  but never read anywhere in the codebase** — it's the obvious, already-wired
  recipient for the FR-3.7 "Daily email digest... Operations lead."
- `Client` has **no `owner` column** (only `Lead.owner` exists, a free-text
  string, not validated as an email). FR-3.7's "Team task digest... Assigned
  team member" therefore can only be built from Lead ownership — see Design
  decision #6 for how this plan handles that gap rather than blocking on a
  schema change to add client ownership (out of scope — a Module 3 change).
- `EmailDraft.status` values actually used in code today: `PENDING`
  (default), `APPROVED` (pushed to Gmail), `SENT`, `REJECTED`
  (`backend/module2_service.py`, `backend/module2_api.py`) — draft_audit
  targets rows stuck at `PENDING`.
- `clickup_service.py::_sync_alert` / `_resolve_open_alert` are already
  generic (not Lead/Client-specific) — both dormant_check and draft_audit
  reuse them directly by importing from `clickup_service`, the same
  cross-module reuse precedent Module 5 already established
  (`tasks.py::_push_notes_items_to_clickup` imports `clickup_service._create_task`).
- Module 1's `Asset.last_changed_count`/`last_run_at` already track
  per-asset change counts from the weekly monitor run — the digest's FR-3.7
  "e-commerce anomalies" section reads these directly, no new Module 1 query
  logic needed.

## 2. Design decisions (defaults set now, not blocking)

1. **A new `orchestration_runs` table**, not a reused one — `Run` (Module 1)
   and `EmailTriageRun` (Module 2) are both scoped to a single asset/account
   run, not the whole-system daily orchestration. Columns: `id, run_type
   (String, e.g. "daily"), started_at, finished_at, status, results_json
   (JSON — the exact dict run_daily_orchestration already builds), error`.
   `run_daily_orchestration` inserts a row at the top (`status="running"`)
   and updates it right before returning (`status="success"`/`"failed"`,
   `finished_at`, `results_json`). This is the "structured log row" SDD §7
   asks for, and gives `digest_delivery` (which runs last) something to
   both read from (this run's own results) and link back to.
2. **FR-O.4's priority helper lives in `tier_scoring.py`**, not a new file —
   it's a one-function extension of the module that already owns
   tier/step business rules: `is_highest_priority(client) -> bool`, `True`
   iff `client.tier == 4` or `client.current_step == "Expansion"` (SRS's
   "Step 6" = `CLIENT_STEPS[6]` = `"Expansion"`, confirmed against
   `web/app/pipeline/page.jsx`'s canonical step list — `Finished/Paused` is
   step 7/terminal, not step 6). Leads have no tier/step-6 equivalent in
   FR-O.4's wording, so this only ever applies to `Client` rows; callers
   holding only `entity_type`/`entity_id` (e.g. reading an `Alert` row) look
   the `Client` up themselves and pass it in — no second signature.
3. **FR-O.4 is threaded into existing priority call sites, not a new
   subsystem.** Two edits: (a) `clickup_service.py`'s client step-overdue
   block (`priority = 1 if days > threshold * 2 else 2`) becomes `priority =
   1 if (is_highest_priority(client) or days > threshold * 2) else 2`; (b)
   `digest_service.py` (Phase 5) puts every open alert whose entity is
   tier-4/Expansion into a dedicated "Highest Priority" section at the top
   of the ops digest, regardless of its own `alert_type`. This satisfies "in
   every output" for the two outputs that actually carry a priority concept
   (ClickUp task priority, digest ordering) without inventing priority
   fields on outputs that don't have one today (e.g. in-app `Notification`
   has no priority column, and adding one is out of scope here).
4. **`dormant_check` is scoped to Clients only**, not Leads. The SDD's
   "14d active / 30d monitoring" shorthand is ambiguous, but Leads already
   have a robust, per-stage stall system (FR-3.3–3.6, `clickup_service.py`)
   that already uses a 14-day default (`lead_stall_days`) — a second,
   cross-stage Lead dormancy check would almost entirely duplicate it.
   Clients have no equivalent "no activity at all" check today (Module 3's
   client check is time-*in-step*, not last-*contact*) — that's the actual
   gap. New threshold `dormant_client_days` (default 30, matching the SDD's
   "30d" figure) — a client (status != Paused) whose most recent inbound
   `EmailMessage` (by `sender_email == client.email`) is older than the
   threshold, or who has no email on file at all with `date_entered_status`
   older than the threshold, is flagged `client_dormant`. Reuses the same
   "most recent EmailMessage for this address" query Module 5's
   `compose_brief` and Module 6's `_recent_activity_summary` already use.
5. **`draft_audit` labels are rule-based, not an LLM call.** FR's own
   language ("label SEND/HOLD/DELETE/REVIEW") is a deterministic
   classification over data the system already has (the parent message's
   `category`/`confidence`), not a judgment call worth spending Groq quota
   on. New threshold `draft_audit_stale_hours` (default 48) — any
   `EmailDraft.status == "PENDING"` untouched (`updated_at`) longer than
   that gets a label:
   - parent `EmailMessage.category` in `{"NOISE", "VENDOR"}` → `DELETE`
     (a draft shouldn't have been generated for this category)
   - `confidence >= 0.85` → `SEND` (safe to approve as-is)
   - `confidence < 0.5` (or `None`) → `REVIEW` (low-confidence, needs a read)
   - anything else → `HOLD` (default bucket)
   This never auto-sends anything (FR-O.3/NFR 6.3 unaffected — it only
   *labels* and *alerts*, the human still approves/rejects via the existing
   Module 2 draft actions).
6. **Team digest recipients: only `Lead.owner` values that look like an
   email address** (`"@" in owner`). There's no user/team directory table
   anywhere in this schema to resolve a bare name to an email, and building
   one is a scope decision well beyond "finish orchestration." Owners that
   aren't email-shaped are grouped into the digest's data but logged as
   `"skipped_no_email"` in the task result rather than silently dropped —
   visible in `run_daily_orchestration`'s result dict, not hidden.
7. **The digest is plain text, sent via the same Gmail-send path Module 5
   already built** (`module2_service._load_gmail_service(...).users().messages().send()`),
   from the first active `EmailAccount` (same selection convention
   `clickup_service._queue_follow_up_draft` already uses). No HTML template,
   no new library — this is an internal ops report, not a client-facing
   document (Module 6 already owns the one place this codebase generates
   formatted documents).
8. **The digest's content is primarily a read of the `alerts` table**, not a
   parallel set of ad-hoc queries. Once dormant_check/draft_audit exist,
   every category FR-3.7 asks for maps onto `Alert.alert_type`: stalled
   leads, overdue clients, reactivation-due, `client_dormant`,
   `draft_stale`, tier changes (via `notification_api` — see gap below).
   "Full action list" = every currently-open (`resolved_at IS NULL`) `Alert`
   row. "Urgent items" = the FR-O.4 highest-priority subset (#3) plus any
   `priority`-1-equivalent alert types. "New leads" and "e-commerce
   anomalies" are the two categories with no `Alert` row today, so those
   stay direct queries (`Lead.created_at >= today`, `Asset.last_changed_count
   > 0 today`).
9. **Tier-change events (`rescore_all_clients`) become an `Alert` row too**,
   not just a `Notification`, so digest's alert-table read (#8) doesn't miss
   them. Small addition to `tier_scoring.py::rescore_all_clients`:
   `entity_type="CLIENT", alert_type="tier_changed"`, and — unlike the
   stall/overdue alerts — resolve it immediately in the same write (a tier
   change is a point-in-time event, not an ongoing condition to track open/
   closed), so it only ever appears in *that day's* digest, never lingers in
   "full action list" as if still unresolved. Digest queries `alert_type ==
   "tier_changed" AND raised_at >= today` separately from the "currently
   open" set for this reason.

## 3. Phase 1 — `orchestration_runs` table + `thresholds` seed rows

New Alembic migration, `down_revision` = current head (`alembic -c
db/alembic.ini heads` — `a1c4e6f8b2d9` as of this writing; re-check, don't
assume). One migration covers both additions:

```python
op.create_table(
    'orchestration_runs',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('run_type', sa.String(), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('status', sa.String(), nullable=False, server_default='running'),
    sa.Column('results_json', sa.JSON(), nullable=True),
    sa.Column('error', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
)
```

Plus two `thresholds` rows (same `op.bulk_insert` pattern as
`7a2f9c1d4b6e_add_thresholds_table.py`):
`dormant_client_days` (30, unit `days`), `draft_audit_stale_hours` (48, unit
`hours`).

Mirror `OrchestrationRun` onto `backend/models.py` (alongside `Run`/
`EmailTriageRun`).

## 4. Phase 2 — FR-O.4 priority flagging

1. `tier_scoring.py`: add
   ```python
   def is_highest_priority(client) -> bool:
       """FR-O.4: Tier 4 clients and clients in Step 6 (Expansion)."""
       if client is None:
           return False
       return client.tier == 4 or client.current_step == "Expansion"
   ```
2. `clickup_service.py`'s client step-overdue block: change the existing
   `priority = 1 if days > threshold * 2 else 2` line to also check
   `tier_scoring.is_highest_priority(client)` (Design decision #3a). Import
   at top of the function, not module level, matching this file's existing
   local-import convention.
3. No other call site changes yet — dormant_check (Phase 3) and the digest
   (Phase 5) both consume this same function when they're built.

## 5. Phase 3 — `dormant_check`

New function, `backend/clickup_service.py::check_dormant_clients(db_session=None) -> dict`
(same file as the other Module 3 alert rules — this is a Module 3 rule, not
a new file, per Design decision #4's scoping):

1. Load `dormant_client_days` via the existing `_load_thresholds(db_session)`.
2. `clients = db_session.query(Client).filter(Client.status != "Paused").all()`.
3. For each: `last_contact = db_session.query(EmailMessage).filter(EmailMessage.sender_email == client.email).order_by(EmailMessage.received_at.desc()).first()`; anchor date = `last_contact.received_at` if found, else `client.date_entered_status`.
4. `condition_met = anchor is None or _days_since(anchor) >= dormant_client_days`.
5. `_sync_alert(db_session, existing_open_task_names, entity_type="CLIENT", entity_id=client.id, alert_type="client_dormant", condition_met=condition_met, list_id=..., api_key=..., name=f"[DORMANT] Client: {label}", description=..., priority=1 if is_highest_priority(client) else 2)` — reuse `_sync_alert`/`_fetch_open_tasks`/`_resolve_open_alert` exactly as `sync_overdue_tasks` already does; skip the ClickUp-task half (same `if not api_key or not list_id: skip` guard) if not configured, but still write/resolve the `Alert` row so the digest's table read (#8) works even without ClickUp configured.
6. Wire into `tasks.py::run_daily_orchestration`, replacing the `dormant_check` stub:
   ```python
   from backend.clickup_service import check_dormant_clients
   run_task("dormant_check", check_dormant_clients)
   ```
   Position: right after `tier_rescore`, before the (now-implemented) block
   in Phase 4 — matches the SDD's task ordering (#7 dormant check, #8 draft
   audit).

## 6. Phase 4 — `draft_audit`

New function, `backend/module2_service.py::audit_stale_drafts(db_session=None) -> dict`
(Module 2 owns `EmailDraft`, so this rule lives with the rest of Module 2's
draft logic, not in `clickup_service.py`):

1. Load `draft_audit_stale_hours` — reuse `clickup_service._load_thresholds`
   (already generic over the whole `thresholds` table, not Module-3-specific
   despite living in that file) rather than writing a second loader.
2. `stale = db_session.query(EmailDraft).join(EmailMessage, EmailDraft.message_id == EmailMessage.id).filter(EmailDraft.status == "PENDING", EmailDraft.updated_at <= cutoff).all()`.
3. For each, compute the label per Design decision #5's rule table.
4. `_sync_alert(..., entity_type="EMAIL_DRAFT", entity_id=draft.id, alert_type="draft_stale", condition_met=True, name=f"[{label}] Draft review: {message.subject or 'Untitled'}", description=f"Draft has been pending {hours}h with no action.\n\nRecommended: {label}\n\nSubject: ...\nTo: {message.sender_email}", priority=1 if label == "DELETE" else 2)` — reuse `clickup_service._sync_alert` (import it) rather than reimplementing dedup.
5. A draft that moves out of `PENDING` (approved/sent/rejected) before the
   next run naturally stops matching the query — resolve its open
   `client_dormant`-style alert the same way `_resolve_open_alert` is used
   elsewhere: call it once per *previously-flagged, now-not-stale* draft.
   Simplest correct approach: at the top of the function, resolve every
   currently-open `draft_stale` alert whose `EmailDraft.status != "PENDING"`
   anymore, before raising new ones for the current stale set.
6. Wire into `tasks.py`, replacing the `draft_audit` stub:
   ```python
   from backend.module2_service import audit_stale_drafts
   run_task("draft_audit", audit_stale_drafts)
   ```

## 7. Phase 5 — `backend/digest_service.py` (new) + `digest_delivery`

Owns DigestComposer + the two send calls (ops digest, team digests).

### 7.1 `_open_alerts(db_session) -> list[Alert]`
`Alert.resolved_at.is_(None)`, ordered by `raised_at` — the "full action
list" (Design decision #8).

### 7.2 `_label_alert(alert, db_session) -> dict`
Resolves an `Alert` row to a human line: loads the `Lead`/`Client`/
`EmailDraft` by `entity_type`/`entity_id`, builds `{"label": ..., "is_urgent": bool}`
— `is_urgent` = `tier_scoring.is_highest_priority(client)` when
`entity_type == "CLIENT"` (loading the `Client`), else `alert.alert_type in
{"new_referral_stalled"}` (already priority-1 in `clickup_service.py`) for
non-Client alerts, else `False`.

### 7.3 `compose_ops_digest(db_session, run: OrchestrationRun) -> str`
Plain-text sections, in FR-3.7's order:
- **Highest Priority** (FR-O.4): alerts where `_label_alert(...)["is_urgent"]`.
- **New Leads Today**: `Lead.created_at >= start_of_today`.
- **Dormant Alerts**: open alerts where `alert_type == "client_dormant"`.
- **Full Action List**: every open alert not already listed above.
- **E-commerce Anomalies**: `Asset` rows where `last_run_at >= start_of_today
  and last_changed_count > 0` — name + changed count.
- Footer: link back to this run (`orchestration_runs.id`) and its
  `started_at`, so the email is self-describing without needing UI.

### 7.4 `compose_team_digest(owner_email: str, db_session) -> str`
Same layout, scoped to `Lead.owner == <the owner string that produced
owner_email>` (Design decision #6) — "their tasks only" per FR-3.7 — pulls
only alerts/new-leads tied to that owner's leads, skips the e-commerce and
dormant-client sections entirely (those aren't lead-owner-scoped).

### 7.5 `send_digest_email(account, to_address: str, subject: str, body: str) -> bool`
Same `_load_gmail_service(...).users().messages().send()` pattern as
`meeting_brief.send_brief_email` — extract the shared raw-message-building
bit into a tiny local helper here rather than importing from
`meeting_brief.py` (that module's function signature is meeting-specific;
duplicating four lines of `EmailMessage`/`base64` boilerplate is cheaper
than a forced shared abstraction for two call sites).

### 7.6 `run_digest_delivery(run: OrchestrationRun, db_session) -> dict`
Entry point called from `tasks.py`:
1. Pick `account = EmailAccount.filter(active==True).order_by(id).first()`;
   skip (`{"skipped": True, "reason": "no active EmailAccount"}`) if none.
2. If `settings.super_admin_email`: compose + send the ops digest; else skip
   that half with a note (mirrors every other "not configured → skip"
   integration in this codebase).
3. Group `Lead.owner` values with an `@` in them (Design decision #6);
   compose + send one team digest per distinct email; count
   non-email-shaped owners as `skipped_no_email`.
4. Return `{"ops_digest_sent": bool, "team_digests_sent": n,
   "skipped_no_email": [...]}`.

Wire into `tasks.py`, replacing the `digest_delivery` stub — this call needs
the current run's `OrchestrationRun` row (Phase 1), so it must run *inside*
`run_daily_orchestration` after that row exists, as the literal last
`run_task(...)` call:
```python
from backend.digest_service import run_digest_delivery
run_task("digest_delivery", lambda: run_digest_delivery(orchestration_run, db_session))
```

## 8. Phase 1 (continued) — wiring `run_daily_orchestration` itself

Once Phases 2–5 exist, `run_daily_orchestration` needs the actual run-log
read/write (Design decision #1), which needs its own DB session distinct
from the per-task ones several existing tasks already open internally:

1. At the top: open one session (`from backend.db import get_session;
   session = next(get_session())`), insert
   `OrchestrationRun(run_type="daily", started_at=now(), status="running")`,
   commit, keep the object.
2. Unchanged: all existing `run_task(...)` calls (each still manages its own
   internal session per the established per-task convention — not
   refactored to share this one, to avoid a cross-cutting change to five
   already-working task functions for this plan's sake).
3. At the bottom, before `return results`: set
   `orchestration_run.finished_at = now()`,
   `orchestration_run.status = "success" if no task result contains "error"
   else "partial_failure"`, `orchestration_run.results_json = results`,
   commit, close the session.
4. Pass `orchestration_run` into `run_digest_delivery` (§7.6) as the last
   call, per §7's note — this is the one task that legitimately needs the
   run row, not a reason to thread it through the other eleven.

## 9. Explicitly out of scope

- Adding a `Client.owner` column / a user-directory table to properly
  resolve "assigned team member" — Design decision #6's `@`-in-owner
  heuristic is the pragmatic stand-in; revisit only if the business actually
  wants per-client ownership, which is a Module 3 schema decision, not this
  plan's.
- HTML-formatted digest emails, or reusing Module 6's Drive/Doc pipeline for
  the digest — Design decision #7.
- A frontend "run history" or "digest archive" view — `orchestration_runs`
  exists for auditability (NFR 6.5) and the digest email itself, not for a
  new UI surface; add one later if someone asks, reusing the same read-only
  detail-section pattern Modules 5/6 already established.
- Revenue/deal-activity tier scoring — `tier_scoring.py`'s existing
  documented gap (`_score_revenue_activity` always 0), untouched by this
  plan.
- Re-litigating the e-commerce monitor's weekly-not-daily cadence
  (`ecommerce_monitor`'s existing `"scheduled_separately"` result) — not
  this plan's task to fix, only to *read from* for the digest's anomalies
  section.

## 10. File-level summary

| File | Change |
|---|---|
| `db/alembic/versions/<new>_add_orchestration_runs.py` | new migration — `orchestration_runs` table + 2 threshold rows |
| `backend/models.py` | add `OrchestrationRun` |
| `backend/tier_scoring.py` | add `is_highest_priority(client)`; `rescore_all_clients` writes an `Alert` row on tier change |
| `backend/clickup_service.py` | client step-overdue priority uses `is_highest_priority`; new `check_dormant_clients()` |
| `backend/module2_service.py` | new `audit_stale_drafts()` |
| `backend/digest_service.py` | new — DigestComposer + send |
| `backend/tasks.py` | `run_daily_orchestration` opens/closes the run-log row; `dormant_check`, `draft_audit`, `digest_delivery` stubs replaced with real calls |

## 11. Suggested build order (phases, as requested)

1. **Phase 1** — schema first, nothing else can write a run row or read the
   new thresholds without it. Verify `orchestration_runs` + the two new
   `thresholds` rows in psql before moving on (same discipline as Modules
   5/6's Phase 1).
2. **Phase 2** — `is_highest_priority` + the one `clickup_service.py` edit.
   Small, isolated, easy to verify against a real Tier-4/Expansion client in
   the dev DB before anything depends on it.
3. **Phase 3** — `dormant_check`. Verify against a client with no recent
   `EmailMessage` rows and `dormant_client_days` temporarily lowered for a
   fast test loop.
4. **Phase 4** — `draft_audit`. Verify against a `PENDING` draft with
   `updated_at` manually backdated past the threshold.
5. **Phase 5 + §8** — the run-log wiring and `digest_service.py` land
   together, since the digest needs the run row to exist first. This is the
   biggest phase — build `compose_ops_digest` and verify its *text output*
   (print, don't send) against real dev-DB data before wiring
   `send_digest_email`, same "verify in isolation before the external call"
   discipline `calendar_service.py` and `deliverable_generator.py` used.

Exit criteria: run `run_daily_orchestration()` end-to-end in staging with at
least one dormant client, one stale draft, one Tier-4/Expansion client, and
one active `EmailAccount` + `SUPER_ADMIN_EMAIL` configured; confirm a real
digest email arrives with all five sections populated, and that
`orchestration_runs` has a `status="success"` row with a populated
`results_json` matching what was logged.
