# Module 5 — Meeting Brief Generator: Implementation Plan

Companion to `docs/SRS_Operations_AI_Agent.txt` (FR-5.1–FR-5.5, NFR 6.1–6.5) and
`docs/SDD_Operations_AI_Agent.txt` (§3.3 Module 5, §4 `meetings` table, §5
task #10, §6 Calendar API integration). Written so any agent — with no other
context than this file plus the repo — can implement Module 5 end to end.

Read `docs/ARCHITECTURE.md` first for repo layout/commands. Read `docs/module4_dev_plan.md`
before starting — Module 5 reuses several of its patterns (fail-soft LLM calls,
Alert-table audit rows, migration numbering) and this plan calls them out by
reference instead of repeating them.

## 1. Current state (verified in code, 2026-09-18)

- No `Meeting` model exists in `backend/models.py`. Needs to be added per SDD
  §4: `meeting_id PK, calendar_event_id, lead_or_client_id FK, brief_generated_at`.
  Also add `entity_type` (LEAD/CLIENT) since, like `alerts`, the FK target is
  polymorphic (a meeting attendee could be a lead or a client) — the SDD's
  "Notes" for `alerts.entity_id` documents this same pattern; `meetings` needs
  the same disambiguator even though the SDD's column list doesn't spell it
  out explicitly.
- No Calendar API integration exists anywhere in `backend/`. `requirements.txt`
  already has `google-api-python-client`, `google-auth-httplib2`,
  `google-auth-oauthlib` (used today for Gmail) — no new Python dependency is
  needed, only a new Google Cloud OAuth scope and a new adapter module.
- `backend/tasks.py:105` has a no-op stub `run_calendar_watcher()` with a
  `# TODO: Implement Module 5 calendar checks` comment — this is the intended
  home for the short-interval check (FR-5.2's "separate short-interval
  CalendarWatcher, not folded into the 07:00 run", SDD §9 risk row).
  `backend/tasks.py:86-88` also has a `calendar_meeting_prep` entry in
  `run_daily_orchestration()` marked `"status": "not_implemented"` — this is
  task #10 in SDD §5 (the 7-day-ahead pull), separate from the short-interval
  check.
- `backend/celery_app.py`'s beat schedule already has a 30-min interval entry
  wired to `run_calendar_watcher` (per `docs/ARCHITECTURE.md`'s "30-min calendar watcher
  (stub, TODO)" note) — confirm this still points at the right task name when
  you implement it; do not add a second beat entry.
- Gmail OAuth already exists end-to-end: `main.py` (`/api/email/oauth/start`,
  `/auth/google/callback`) drives a server-side Google OAuth2 flow whose
  tokens are stored on `EmailAccount.metadata_json` (see
  `backend/models.py:238-253`), and `module2_service.py:780-820` rebuilds a
  `Credentials` object from that stored token to call
  `build("gmail", "v1", credentials=creds, cache_discovery=False)`. Module 5
  reuses this exact same OAuth token (same Google Cloud project, same user
  grant) — per SDD §6 ("Calendar API — OAuth 2.0, same Google Cloud project as
  Gmail") — it does NOT need its own login flow, only an added scope.
- No Claude API integration exists anywhere in the repo — Modules 1, 2, and 4
  all use Groq (`openai/gpt-oss-20b` via `_groq_clients()` /
  `_extract_json()` in `module2_service.py`, reused by `lead_extractor.py`).
  The SDD's "Claude API" references (§2.1, §3.3.1 BriefComposer, §6) describe
  the target architecture, but Module 4 already documented and shipped a
  divergence to Groq-only for cost/simplicity. Module 5 should follow the
  same precedent for its one LLM call (talking-point generation, FR-5.3) —
  see Design decision #1 below.
- `backend/clickup_service.py` already has the exact ClickUp create-task /
  dedup-by-`(entity_id, alert_type)` pattern Module 5 needs for FR-5.5
  (`_resolve_open_alert` / `_sync_alert`) — reuse it, don't reimplement.
- `backend/notification_api.py::create_notification(title, message, type,
  action_url)` is the existing in-app notification helper, already used by
  `lead_intake.py`'s FR-4.6 alert and by `clickup_service.py`'s Module 3
  alerts.

## 2. Design decisions (defaults set now, not blocking)

1. **LLM provider: Groq**, not Claude, for FR-5.3 talking-point generation —
   matching the precedent Module 4 already set (`docs/module4_dev_plan.md`
   §2.1) and reusing `module2_service.py`'s `_groq_clients()` /
   `_extract_json()` calling convention. Do not add a second LLM SDK. If the
   Claude API is ever wired in for another module, revisit this — out of
   scope for Module 5.
2. **Calendar read scope only.** Request
   `https://www.googleapis.com/auth/calendar.readonly` alongside the existing
   Gmail scopes in `main.py`'s OAuth flow. Module 5 never writes to the
   calendar (FR-5.1 says "read all calendar events"; nothing in FR-5.1–5.5
   requires writing an event), so no `calendar.events` write scope is
   requested. This does mean re-consent: the existing stored Gmail token in
   `EmailAccount.metadata_json` won't have this scope yet — the OAuth flow
   must be re-run once after this change ships (document this as a manual
   deploy step, don't try to silently upgrade scopes at runtime).
3. **Brief delivery is a real send, not a Gmail draft — and this does NOT
   violate NFR 6.3.** FR-5.4 says the brief is "delivered by email to the
   meeting organizer" (i.e., the internal ops user who owns the account —
   `EmailAccount.email_address`), not to the client or lead. NFR 6.3's "no
   client-facing message... without human approval" constrains messages sent
   *to* leads/clients; a brief sent to the organizer's own inbox is an
   internal notification, structurally identical to the in-app
   `Notification` rows every other module already auto-creates. Implement it
   as `service.users().messages().send(...)` (a real send, matching the one
   existing `drafts().send()` call pattern in `module2_service.py:944` for
   structure, but calling `send` directly since there is no client-facing
   draft/approval step here) addressed to `EmailAccount.email_address` — never
   to `lead.email` / `client.email`.
4. **NotesScanner's "designated notes inbox" = the same Gmail account,
   filtered by subject/sender convention**, not a second mailbox. Concretely:
   look for inbound `EmailMessage` rows received after the meeting's end time
   whose subject or sender matches a configurable convention (e.g. subject
   contains "notes" or "recap", or sender is a known notetaking tool). Keep
   the exact matching rule in the `thresholds` config table
   (`key="module5_notes_subject_pattern"` or similar) per NFR 6.4 — do not
   hard-code the string. If no match is found within a configurable window
   (default 24h after meeting end), skip silently; this is expected to miss
   sometimes and is not an error.
5. **`brief_generated_at` is the sole de-dup key for FR-5.2.** Before
   generating a brief for a calendar event, check for an existing `Meeting`
   row with that `calendar_event_id` and a non-null `brief_generated_at`; skip
   if found. This mirrors the `alerts` dedup pattern (SDD §9) but keyed on the
   `meetings` table directly since there's no "resolve" concept for a
   one-shot brief.
6. **Attendee matching reuses Module 2's `match_crm_entity`.** Do not write a
   second sender-matching function — `backend/module2_store.py`'s
   `match_crm_entity(email)` (used today by Module 2's ContactMatcher path,
   per `docs/module3_status_and_plan.md`) already resolves an email address
   to a `Lead` or `Client` row. CalendarWatcher calls the same function
   per-attendee.
7. **Failure handling matches SDD §6 exactly**: if the Calendar API call
   fails, skip Module 5 for that run entirely (log and return) — do not
   partially process events. This is a stricter fail-soft than the
   per-lead/per-alert granularity elsewhere in the codebase, but it's what
   the SDD's Integration Design table explicitly specifies for this
   integration, so don't generalize the usual "skip this one item, continue
   the loop" pattern here.

## 3. Phase 1 — schema

Add to `backend/models.py`, alongside `Lead`/`Client`/`Alert`:

```python
class Meeting(Base):
    __tablename__ = 'meetings'
    id = Column(Integer, primary_key=True, autoincrement=True)
    calendar_event_id = Column(String, nullable=False, unique=True)
    entity_type = Column(String, nullable=False)   # "LEAD" or "CLIENT"
    entity_id = Column(Integer, nullable=False)
    organizer_email = Column(String, nullable=True)
    starts_at = Column(DateTime(timezone=True), nullable=False)
    ends_at = Column(DateTime(timezone=True), nullable=True)
    brief_generated_at = Column(DateTime(timezone=True), nullable=True)
    notes_processed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
```

New Alembic migration `db/alembic/versions/<hash>_add_meetings_table.py`,
`down_revision` = the current head (check `alembic -c db/alembic.ini heads`
at implementation time — do not hard-code a guess; the head has moved since
`5b8c7d3e1f4a_add_lead_tier_score.py` if other work has landed). Add an index
on `(entity_type, entity_id)` matching the existing `Alert` table's index
pattern in `backend/models.py`.

Also add two `thresholds` rows (seeded via the same mechanism the existing
`7a2f9c1d4b6e_add_thresholds_table.py` migration or its seed data uses — check
how `_load_thresholds` in `clickup_service.py` reads defaults and mirror it):
- `module5_notes_subject_pattern` (default e.g. `"notes|recap|summary"`)
- `module5_notes_scan_window_hours` (default `24`)

Run `alembic -c db/alembic.ini upgrade head` against the dev DB and verify
`\d meetings` in psql before moving on.

## 4. Phase 2 — `backend/calendar_service.py` (new)

Thin adapter, mirroring the structure of `backend/clickup_service.py` (one
integration per file, per docs/ARCHITECTURE.md's architecture notes) and reusing
`module2_service.py`'s Gmail-credentials-rebuild pattern
(`module2_service.py:780-820`) for the Calendar API client instead of
duplicating it — extract a shared `_build_google_credentials(account)` helper
if one doesn't already exist cleanly separated from `_gmail_service()`, or
call the existing helper and swap `build("gmail", "v1", ...)` for
`build("calendar", "v3", ...)`.

Functions needed:
- `list_upcoming_events(account, days_ahead=7) -> list[dict]` — calls
  `service.events().list(calendarId="primary", timeMin=..., timeMax=...,
  singleEvents=True, orderBy="startTime")`. FR-5.1.
- `list_events_starting_soon(account, within_minutes=30) -> list[dict]` — same
  call with a tight `timeMin`/`timeMax` window, used by the short-interval
  check. FR-5.2.
- Both return normalized dicts: `{event_id, summary, start, end, attendees:
  [email, ...], organizer_email}`.
- On any `HttpError`/auth failure: log and return `[]` (Design decision #7 —
  the caller treats an empty list from a failed call the same as "no events",
  which satisfies "skip Module 5 for the run" without a separate exception
  path threaded through every call site).

## 5. Phase 3 — `backend/meeting_brief.py` (new)

Owns BriefComposer + NotesScanner (SDD §3.3.1).

### 5.1 `compose_brief(entity_type, entity_id, event, db_session) -> dict | None`

1. Load the `Lead` or `Client` row by `entity_id`/`entity_type`.
2. Pull current stage/step: `lead.pipeline_stage` or
   `client.current_step`. Last contact date: most recent `EmailMessage` for
   that sender email. Open action items: query `EmailActionItem` (existing
   Module 2 model) filtered to that sender, if any exist — if the model
   doesn't currently support filtering by CRM entity, note that as a gap and
   fall back to an empty list rather than blocking the brief (fail-soft, FR-O.2
   spirit even though this is Module 5 not orchestration).
3. Talking points (FR-5.3): one Groq call, same shape as
   `lead_extractor.py`'s `extract()` — `_groq_clients()` loop, JSON response
   format, quota-gated via
   `module2_store.check_and_increment_daily_llm_usage`. Prompt: recent thread
   history (last N `EmailMessage` bodies for this sender) + current
   stage/step → 3-5 bullet talking points. Fail-soft: on failure, return the
   brief with `talking_points: []` rather than `None` — a brief missing
   talking points is still useful (stage/last-contact/action-items are still
   real data), unlike Module 4 where a failed classification has no safe
   default value.
4. Return `{entity_type, entity_id, stage_or_step, last_contact_at,
   action_items, talking_points}`.

### 5.2 `send_brief_email(account, organizer_email, event, brief) -> bool`

Builds a plain-text/HTML email body from the brief dict, sends via
`service.users().messages().send()` (Design decision #3) to
`organizer_email` (= `account.email_address`, never the lead/client's
address). Returns `True`/`False`; caller sets `Meeting.brief_generated_at`
only on `True`.

### 5.3 `scan_for_notes(meeting: Meeting, db_session) -> list[str]`

Runs after `meeting.ends_at` has passed (checked by the caller, not this
function). Queries `EmailMessage` received after `ends_at` within the
`module5_notes_scan_window_hours` threshold, filtered by the
`module5_notes_subject_pattern` threshold (Design decision #4). If a match is
found, extracts action items via one more fail-soft Groq call (same pattern
as 5.1 step 3) and returns a list of strings; `[]` if no match or extraction
fails. Caller pushes each item to ClickUp via the existing
`clickup_service.py` task-creation helper and sets
`meeting.notes_processed_at`.

## 6. Phase 4 — wire into `tasks.py` and `celery_app.py`

1. **`run_calendar_watcher()`** (`backend/tasks.py:105`, already scheduled
   every 30 min per `celery_app.py`) — replace the TODO body with FR-5.2's
   short-interval check:
   - For each active `EmailAccount`: `calendar_service.list_events_starting_soon(account, within_minutes=30)`.
   - For each event, for each attendee email: `module2_store.match_crm_entity(email)`.
   - On first match, dedup-check `Meeting.calendar_event_id`; if new, insert a
     `Meeting` row, call `meeting_brief.compose_brief(...)` +
     `send_brief_email(...)`, set `brief_generated_at` on success.
   - Also: for any `Meeting` row whose `ends_at` has passed and
     `notes_processed_at IS NULL`, run `scan_for_notes` and push results to
     ClickUp. (This half of the check doesn't strictly need the 30-min
     cadence FR-5.2 asks for, but reusing the existing scheduled task instead
     of adding a second Celery beat entry keeps the schedule simple — flag
     this choice in the PR description rather than silently deviating.)
2. **`run_daily_orchestration()`**'s `calendar_meeting_prep` task (currently
   `not_implemented` at `tasks.py:88`) — implement as SDD §5 task #10 (the
   7-day-ahead pull): call `calendar_service.list_upcoming_events(account,
   days_ahead=7)`, upsert a `Meeting` row per event (without generating a
   brief yet — that happens later via the short-interval check when the
   meeting is actually ≤30 min away). This satisfies FR-5.1 as a distinct
   task from FR-5.2's precision-timed check, matching the SDD's explicit
   separation (§5 footnote: "a 7-day-ahead pull at 07:00 alone would miss
   same-day timing precision").
3. On any Calendar API failure in either path: catch, log, `return` without
   raising — per Design decision #7, `run_daily_orchestration`'s existing
   `run_task()` fail-soft wrapper (already used for all 12 tasks) handles the
   daily-run side of this for free; `run_calendar_watcher` needs its own
   try/except since it isn't wrapped by `run_task()`.

## 7. Phase 5 — frontend (minimal, matches Module 4's precedent)

FR-5.1–5.5 don't require new UI — the brief is emailed, and follow-up items
land in ClickUp. The one useful surface: show upcoming/past meetings on the
lead/client detail views already built in `web/app/pipeline/page.jsx` (the
`LeadDetailModal` from Module 4). Add a `GET /api/setup/contacts/{id}/meetings`
endpoint in `setup_api.py` returning that entity's `Meeting` rows
(`calendar_event_id`, `starts_at`, `brief_generated_at`,
`notes_processed_at`), and a small "Meetings" section in the existing detail
modal — same `DetailRow` pattern Module 4 already added. Keep it read-only;
nothing in the SRS asks for meeting management from the UI.

## 8. Explicitly out of scope

- Swapping Groq for Claude anywhere (matches Module 4's precedent; a future
  cross-module decision, not Module 5's to make unilaterally).
- Writing to the calendar (creating/editing events) — FR-5.1 only requires
  reading.
- A second/separate notes-inbox mailbox — Design decision #4 uses the
  existing account.
- Any change to Module 3, 4, or 6. Module 5 only *reads* lead/client state
  (SDD §2.2) — never write to `leads`/`clients` tables from this module.
- Digest delivery / the final "assemble the digest" step (SDD §5 task #12,
  orchestration's job, already stubbed `not_implemented` — leave it for
  whichever module/phase implements the digest itself).

## 9. File-level summary

| File | Change |
|---|---|
| `backend/models.py` | Add `Meeting` model |
| `db/alembic/versions/<new>_add_meetings_table.py` | New migration |
| `backend/calendar_service.py` | New — Calendar API adapter |
| `backend/meeting_brief.py` | New — BriefComposer + NotesScanner |
| `backend/tasks.py` | Implement `run_calendar_watcher`; implement `calendar_meeting_prep` in `run_daily_orchestration` |
| `backend/celery_app.py` | Verify existing 30-min beat entry still targets `run_calendar_watcher` correctly; no new entry needed |
| `main.py` | Add `calendar.readonly` scope to the existing Gmail OAuth flow |
| `backend/setup_api.py` | Add `GET /api/setup/contacts/{id}/meetings` |
| `web/app/pipeline/page.jsx` | Add read-only "Meetings" section to `LeadDetailModal` |

## 10. Suggested build order

1. Phase 1 (schema) — nothing else can be tested without it.
2. Phase 2 (`calendar_service.py`) — verify `list_upcoming_events` against a
   real Google account with at least one future event before writing
   anything downstream; this is the one genuinely new external integration
   and the riskiest thing to get wrong (OAuth scope, credential rebuild).
3. Phase 4 step 2 (`calendar_meeting_prep` in the daily run) — simplest
   consumer of Phase 2, good integration checkpoint.
4. Phase 3 (`meeting_brief.py`) — build `compose_brief` before
   `send_brief_email` before `scan_for_notes`, testing each against real data
   (a real lead/client with email history) before moving to the next.
5. Phase 4 step 1 (`run_calendar_watcher`) — wires everything together.
6. Phase 5 (frontend) — last, and easiest to skip/defer if time-boxed, since
   nothing in FR-5.1–5.5 strictly requires it.

Exit criteria, per SDD §8.1: "Brief generated and emailed for a real calendar
event in staging." Test this manually against a real Google Calendar event
before considering Module 5 done — don't rely on unit tests alone for the
OAuth/Calendar-API integration surface.
