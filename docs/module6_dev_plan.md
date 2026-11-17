# Module 6 — Deliverable Generator: Implementation Plan

Companion to `docs/SRS_Operations_AI_Agent.txt` (FR-6.1–FR-6.4, NFR 6.1–6.5) and
`docs/SDD_Operations_AI_Agent.txt` (§3.4 Module 6, §4 `deliverables` table, §5
task list, §6 Drive API integration). Written so any agent — with no other
context than this file plus the repo — can implement Module 6 end to end.

Read `docs/ARCHITECTURE.md` first for repo layout/commands. Read `docs/module5_dev_plan.md`
before starting — Module 6 reuses several of its patterns (service-account
Google API auth via `google_sheets_service.py`, fail-soft LLM calls, dedup via
a nullable "generated" timestamp column, documented beat-schedule divergences)
and this plan calls them out by reference instead of repeating them.

## 1. Current state (verified in code, 2026-09-18)

- The `deliverables` table **already exists** and already matches the SDD's
  column list exactly: `id, client_id FK→clients, step, generated_at,
  drive_link, created_at, updated_at` (`backend/models.py::Deliverable`,
  migration `db/alembic/versions/3c8e5a0f2d91_add_alerts_proposals_deliverables.py`).
  No new columns and no unique constraint on `(client_id, step)` — see Design
  decision #4 for why a uniqueness constraint would actually be wrong here.
  **Phase 1 (schema) is therefore a no-op** — confirm this against
  `alembic -c db/alembic.ini heads` (currently `a1c4e6f8b2d9`, from Module 5)
  before assuming no migration is needed, in case other work has landed since.
- No Drive API integration exists anywhere in `backend/`. `requirements.txt`
  already has `google-api-python-client` / `google-auth` (used today for
  Gmail, Calendar, and Sheets) — no new Python dependency is needed, only a
  new OAuth scope on the existing **service account** (not the Gmail OAuth
  flow — Drive here uses the same unattended-cron auth as Sheets, per SDD §6:
  "Drive API — Service account").
- `backend/google_sheets_service.py` is the pattern to copy for
  `_get_service()`-style service-account auth (`google.oauth2.service_account`
  + `settings.google_service_account_json`) — Module 6 adds the Drive scope
  to a sibling function rather than duplicating credential-loading logic
  ad hoc.
- `backend/setup_api.py::update_step` (`PATCH /api/setup/contacts/{id}/step`)
  is the **FR-3.13 step-completion event** — this codebase has no separate
  "mark step complete" action; moving a client to a new step *is* the
  completion event (the old step is appended to `completed_steps` in the same
  call). This is the one and only trigger point for FR-6.2.
- `web/app/pipeline/page.jsx`'s `CLIENT_STEPS` array is the authoritative step
  list: `Client Presentation, Pre-Client Onboarding, Reimbursement Strategy &
  Payment, Infrastructure Setup, Placement, Marketing & Social Media Outreach,
  Expansion, Finished/Paused`. FR-6.1's six template names map onto the middle
  six 1:1 (see Phase 2) — `Client Presentation` (entry step) and
  `Finished/Paused` (terminal step) have no deliverable, matching FR-6.1's
  "Steps 1–6" wording exactly.
- Module 6 is **not** one of the SDD §5 daily orchestration's 12 tasks — it's
  purely event-triggered off Module 3 step transitions, plus its own
  Monday-only FR-6.4 report. `run_daily_orchestration` has no
  `deliverable_generation` entry today because there isn't one in the spec to
  stub — see Design decision #6 for how "retry next run" (SDD §6) still gets
  satisfied without inventing a task the SDD doesn't list.
- No `ClientDetailModal` exists in `web/app/pipeline/page.jsx` — only
  `LeadDetailModal` (added for Module 4). `ClientCard` has no click-to-open
  detail view at all today.

## 2. Design decisions (defaults set now, not blocking)

1. **LLM provider: Groq** (if used at all — see #5), matching the precedent
   Module 4/5 already set. Module 6's core job (FR-6.1–6.3) is template
   merge, not generation — no LLM is required for the six step deliverables.
2. **TemplateStore is versioned repo files, not a DB config table.**
   `backend/deliverable_templates/*.html`, one file per step, using
   `string.Template` `$placeholder` syntax (stdlib, no new dependency, and
   `$` doesn't collide with HTML/CSS braces the way `{}` would). This is a
   deliberate departure from NFR 6.4's "business rules... shall be stored as
   configuration" — document *content* (what an onboarding packet says) is
   not a business rule (a day-count threshold or a regex), so it belongs with
   the other versioned, code-reviewed assets, same as Module 2's system
   prompts. The `thresholds` table stays reserved for actual tunable rules.
3. **Step → template mapping** (FR-6.1's template list, in `CLIENT_STEPS`
   order):

   | `Client.current_step` | Template file | FR-6.1 name |
   |---|---|---|
   | `Pre-Client Onboarding` | `onboarding_packet.html` | Onboarding packet |
   | `Reimbursement Strategy & Payment` | `reimbursement_memo.html` | Reimbursement memo |
   | `Infrastructure Setup` | `infrastructure_checklist.html` | Infrastructure checklist |
   | `Placement` | `distributor_tracker.html` | Distributor tracker |
   | `Marketing & Social Media Outreach` | `marketing_brief.html` | Marketing brief |
   | `Expansion` | `expansion_roadmap.html` | Expansion roadmap |

   `Client Presentation` and `Finished/Paused` are not in this map — a step
   transition into either of those never generates a deliverable.
4. **Dedup key is "a `Deliverable` row exists for `(client_id, step)`", not a
   DB unique constraint.** The weekly report (#7) reuses the same table with
   a repeating sentinel `step` value ("Weekly Status Report"), so a
   `UniqueConstraint(client_id, step)` would break week 2's insert. Dedup is
   application-level: for the six step deliverables, "does any row exist for
   this exact `(client_id, step)` pair" (a client only enters a given step
   once in the normal flow — re-entry is out of scope, see §8); for the
   weekly report, "does a row exist with `generated_at` inside the last 6
   days" (idempotency guard against a re-fired beat task, not a hard weekly
   lock).
5. **A `Deliverable` row is inserted *before* the Drive call, not after.**
   SDD §6's Drive failure-handling is explicit: *"On failure, leave
   deliverable generation pending and retry next run."* That requires
   something durable to retry against. `generate_for_step` therefore: (a)
   inserts a `Deliverable(client_id, step)` row with `generated_at=NULL` if
   one doesn't already exist, committing immediately; (b) attempts the
   render+Drive-upload; (c) on success, fills in `generated_at`/`drive_link`
   on that same row; (d) on failure, logs and leaves the row pending. A
   separate `retry_pending()` (Design decision #6) later finds and completes
   rows still stuck at `generated_at IS NULL`.
6. **No new daily-orchestration task in the SDD's literal 12; the retry lives
   in `run_daily_orchestration` anyway, explicitly flagged as a divergence.**
   The SDD's 12-task list (§5) has no Module 6 entry — Module 6 is
   event-triggered. But #5's "retry next run" needs a "next run" to hook.
   Rather than adding a 13th standalone Celery beat schedule just for
   retries, `run_daily_orchestration` gets one more `run_task(...)` call
   (`deliverable_retry`, positioned right before the existing `sheets` task
   so a retried deliverable's link makes it into the same day's sheet sync).
   This mirrors the exact divergence-handling style already used for
   `ecommerce_monitor` and Module 5's calendar-watcher notes scan — flag it
   in code comments and the PR description, don't silently deviate.
7. **FR-6.4's weekly report is its own Celery beat task**, `run_weekly_status_reports`,
   Monday morning (`crontab(hour=6, minute=0, day_of_week=1)` — this
   codebase's Celery convention, confirmed against the existing
   `weekly_product_monitor` entry, is `day_of_week=0` → Sunday, so
   `day_of_week=1` → Monday), scheduled before the 07:00 daily orchestration
   so a fresh report doesn't race that run's sheet sync. It reuses the same
   `DocComposer`/`DriveWriter` machinery with a seventh template
   (`weekly_status_report.html`) and the sentinel `step="Weekly Status
   Report"`. FR-3.14 already says Paused clients are suppressed from weekly
   reports — filter `Client.status != "Paused"`, matching Module 3's existing
   Paused-suppression convention in `clickup_service.py`.
8. **Drive scope is the broad `https://www.googleapis.com/auth/drive`, not
   `drive.file`.** `drive.file` only grants access to files the app itself
   created — but locating each client's *pre-existing* Drive folder (created
   by a human, shared with the service account ahead of time) requires
   listing/searching folders the app didn't create. This is a deliberately
   wider scope than Module 5's calendar-readonly narrowing; call it out in
   the PR description rather than silently granting it.
9. **Service accounts have no personal Drive storage quota** — every file
   Module 6 creates must live inside a Shared Drive, or inside a folder a
   real human has shared with the service account email with Editor access
   (exactly like `GOOGLE_SHEET_ID` already requires the sheet to be shared
   with that same service account). Document this as a manual one-time admin
   step in `.env.example`, not something the code can set up itself.
10. **If `GOOGLE_DRIVE_ROOT_FOLDER_ID` is unset, skip Module 6 entirely** and
    return `{"skipped": True, ...}`, matching the existing
    `google_sheets_service.py` / `clickup_service.py` "not configured →
    skip, don't error" convention.

## 3. Phase 1 — schema

No migration needed (see §1) — `Deliverable` already matches spec. If a
future audit finds it doesn't (e.g. columns were altered since this was
written), reconcile against the table in §1 before continuing.

Add one setting: `backend/settings.py` gets `google_drive_root_folder_id:
str | None = None`, loaded from `GOOGLE_DRIVE_ROOT_FOLDER_ID` (same
`_env_path`-free string pattern as `google_sheet_id`). Add a commented
example to `.env.example` under the existing "Google Workspace APIs (Modules
3–6)" section, next to `GOOGLE_SHEET_ID`, with a one-line comment on sharing
the folder with the service account (Design decision #9).

## 4. Phase 2 — `backend/deliverable_templates/*.html` (new directory)

Seven files, `string.Template` `$placeholder` syntax, plain HTML (Drive's
upload-time conversion to a native Google Doc accepts `text/html` and
preserves basic structure — headings, paragraphs, lists):

- `onboarding_packet.html`, `reimbursement_memo.html`,
  `infrastructure_checklist.html`, `distributor_tracker.html`,
  `marketing_brief.html`, `expansion_roadmap.html` — one per §2.3's mapping.
- `weekly_status_report.html` — FR-6.4.

Shared placeholder set, populated by `_client_merge_fields()` in Phase 3:
`$company_name, $contact_name, $email, $current_step, $tier, $tier_score,
$status, $days_in_step, $date_entered_step, $generated_date`. The weekly
report template additionally accepts `$recent_activity_summary` (may render
as an empty string — see Design decision #7 / Phase 3's fail-soft Groq call).

Each step template's body content should reflect its FR-6.1 name (e.g.
`infrastructure_checklist.html` is a checklist layout, `expansion_roadmap.html`
reads as a roadmap) — these are real content-authoring work, not another
code decision; a placeholder skeleton per file is enough to unblock Phase 3
development, with real copy filled in before this is considered done.

## 5. Phase 3 — `backend/deliverable_generator.py` (new)

Owns TemplateStore + DocComposer + DriveWriter (SDD §3.4.1) as one module —
at this scale (7 templates, one merge function, one Drive call) three
separate files would be over-structuring, same reasoning `module4_dev_plan.md`
§5 gave for not splitting BriefComposer further.

```python
STEP_TEMPLATES: dict[str, tuple[str, str]]   # step name -> (template file, doc title prefix)
WEEKLY_TEMPLATE = ("weekly_status_report.html", "Weekly Status Report")
WEEKLY_STEP_LABEL = "Weekly Status Report"    # sentinel Deliverable.step value
```

- `_client_merge_fields(client, db_session) -> dict[str, str]` — company/
  contact/email/step/tier/tier_score/status/days-in-step, all stringified
  (never `None` — substitute `"—"` for missing values so templates don't
  render `"None"`).
- `_render_template(template_file: str, fields: dict) -> str` — reads
  `backend/deliverable_templates/<template_file>`, `string.Template(...).safe_substitute(fields)`.
- `_drive_service()` — service-account auth, scopes `["https://www.googleapis.com/auth/drive"]`
  (Design decision #8), reusing `settings.google_service_account_json` (same
  key file as `google_sheets_service._get_service()` — do not add a second
  credentials file setting).
- `_find_or_create_client_folder(service, client) -> str` — `files().list()`
  query `name = '<folder name>' and mimeType = 'application/vnd.google-apps.folder' and '<root>' in parents and trashed = false`;
  create via `files().create(...)` if no match. Folder name:
  `f"{client.company_name or client.contact_name or client.email} (C-{client.id})"`.
- `_create_doc(service, folder_id, title, html) -> tuple[str, str]` — `files().create()`
  with `mimeType='application/vnd.google-apps.document'` and
  `media_body=MediaIoBaseUpload(BytesIO(html.encode()), mimetype='text/html')`,
  `fields='id, webViewLink'`. Returns `(file_id, web_view_link)`.
- `_complete_deliverable(deliverable, client, template_file, title, db_session) -> bool` —
  shared by `generate_for_step` and `retry_pending`: render → drive service →
  find/create folder → create doc → on success, set
  `deliverable.generated_at`/`drive_link`, commit, return `True`; on any
  exception, log and return `False` (row stays pending — Design decision #5).
- `generate_for_step(client, step: str, db_session) -> Deliverable | None` —
  no-op (`None`) if `step not in STEP_TEMPLATES`; else get-or-create the
  pending row (Design decision #4/#5), skip if already `generated_at is not
  None`, otherwise call `_complete_deliverable`.
- `retry_pending(db_session=None) -> dict` — queries
  `Deliverable.filter(generated_at.is_(None))`, joins `Client`, calls
  `_complete_deliverable` for each; returns `{"attempted": n, "completed": n}`.
  This is what `run_daily_orchestration`'s new task calls (Design decision #6).
- `generate_weekly_reports(db_session=None) -> dict` — FR-6.4: for every
  `Client.status != "Paused"`, skip if a `Deliverable(step=WEEKLY_STEP_LABEL)`
  row exists with `generated_at` within the last 6 days; else insert a
  pending row and call `_complete_deliverable`. Optionally enriches
  `$recent_activity_summary` via one fail-soft Groq call (same
  `_groq_clients()`/`_extract_json()`/`check_and_increment_daily_llm_usage`
  convention as `meeting_brief.py`) summarizing the client's last 5
  `EmailMessage` rows — on quota exhaustion or API failure, the field is just
  `""` and the report still generates (fail-soft, not blocking).

All entry points return `{"skipped": True, "reason": ...}` immediately if
`settings.google_drive_root_folder_id` is unset (Design decision #10) — check
this once, at the top of `generate_for_step`/`retry_pending`/
`generate_weekly_reports`, not buried inside `_drive_service()`.

## 6. Phase 4 — wire into `setup_api.py`, `tasks.py`, `celery_app.py`

1. **`setup_api.py::update_step`** — immediately after `db.commit(); db.refresh(client)`,
   call `deliverable_generator.generate_for_step(client, body.step, db)`.
   `generate_for_step` must never raise (internal try/except in
   `_complete_deliverable`), but wrap the call site in its own try/except
   anyway (log-and-continue) as defense-in-depth — a Module 6 failure must
   never break the Module 3 step-update response, matching FR-O.2's fail-soft
   contract even though this isn't inside `run_task()`.
2. **`tasks.py::run_daily_orchestration`** — replace nothing (there's no
   existing stub for this), add one new `run_task("deliverable_retry",
   lambda: deliverable_generator.retry_pending())` call, positioned
   immediately before the existing `sheets` task (§2 Design decision #6).
3. **`tasks.py`** — new `run_weekly_status_reports()` Celery task, calling
   `deliverable_generator.generate_weekly_reports()` inside a top-level
   try/except (own try/except needed — like `run_calendar_watcher`, this task
   isn't wrapped by `run_task()`'s fail-soft helper).
4. **`celery_app.py`** — new beat entry:
   ```python
   "weekly_status_reports": {
       "task": "backend.tasks.run_weekly_status_reports",
       "schedule": crontab(hour=6, minute=0, day_of_week=1),  # Every Monday at 6:00 AM
   },
   ```
5. **`google_sheets_service.py`** (FR-6.3's "...and linked from the master
   tracking sheet"): add a `"Latest Deliverable"` column to `CLIENT_HEADERS`;
   in `_build_clients_rows`, build one `{client_id: drive_link}` dict up front
   via a single query for the most recent non-null-`generated_at`
   `Deliverable` per client (avoid an N+1 query per row), then look up per
   client when building rows.

## 7. Phase 5 — frontend (minimal, easiest to defer if time-boxed)

FR-6.1–6.4 don't require in-app UI — delivery is via Drive + the tracking
sheet, same reasoning `module5_dev_plan.md` §7 gave for its Meetings section.
If done:

- `GET /api/setup/contacts/{id}/deliverables` in `setup_api.py`, symmetric to
  Module 5's `/meetings` endpoint, returning `id, step, generated_at,
  drive_link` for that client's rows (`entity_id` filter is just `client_id`
  here — `deliverables` isn't polymorphic like `alerts`/`meetings`, it only
  ever belongs to a `Client`).
- `web/app/pipeline/page.jsx` has no `ClientDetailModal` today (`ClientCard`
  doesn't open anything on click, unlike `LeadCard`). Adding one is a bigger
  lift than Module 5's frontend phase was — it requires wiring a new
  click-to-open state + modal component, not just adding a section to an
  existing modal. If built: mirror `LeadDetailModal`'s structure, show
  company/contact/tier/status plus a "Deliverables" list (title + `drive_link`
  + `generated_at`, or "pending" if `generated_at is null`).

## 8. Explicitly out of scope

- Writing to `leads`/`clients` from this module — Module 6 only reads
  `Client` state (SDD §2.2: "Module 6 reads client state to know which
  deliverable to generate"), same constraint Module 5 had on `Lead`/`Client`.
- A template-editing UI or moving template content into the `thresholds`
  table — Design decision #2.
- Re-generating a deliverable if a client re-enters a step it already
  produced a document for (e.g. moved back then forward again) — the dedup
  key in Design decision #4 treats the first row as final; this is an edge
  case with no SRS guidance either way.
- Emailing the weekly status report — FR-6.4 only requires it be generated
  (and FR-6.3's storage/link requirement is satisfied the same way as the six
  step deliverables); no digest-style send is specified.
- Managing per-file/per-folder Drive sharing permissions in code — inherited
  from the root folder's existing sharing config (Design decision #9), a
  one-time manual admin setup, not a runtime concern.
- Swapping Groq → Claude for the optional weekly-summary line — same
  deferred-decision precedent as Modules 4/5.
- Any change to Modules 1–5 or the `meetings`/`alerts`/`proposals` tables.

## 9. File-level summary

| File | Change |
|---|---|
| `backend/settings.py` | add `google_drive_root_folder_id` |
| `.env.example` | document `GOOGLE_DRIVE_ROOT_FOLDER_ID` + sharing prerequisite |
| `backend/deliverable_templates/*.html` | new — 7 template files (§4) |
| `backend/deliverable_generator.py` | new — TemplateStore + DocComposer + DriveWriter |
| `backend/setup_api.py` | `update_step` calls `generate_for_step` after commit |
| `backend/tasks.py` | `run_daily_orchestration` gains `deliverable_retry`; new `run_weekly_status_reports` task |
| `backend/celery_app.py` | new Monday beat entry for `run_weekly_status_reports` |
| `backend/google_sheets_service.py` | `CLIENT_HEADERS` gains "Latest Deliverable" column |
| `backend/setup_api.py` (Phase 5) | `GET /api/setup/contacts/{id}/deliverables` |
| `web/app/pipeline/page.jsx` (Phase 5) | new `ClientDetailModal`, optional |

## 10. Suggested build order

1. Phase 1 — confirm no migration is actually needed (don't skip the check).
2. Phase 2 — write the 7 templates first; pure content, no external calls,
   easy to sanity-check by rendering with `string.Template` in a REPL before
   any Drive code exists.
3. Phase 3, `_client_merge_fields` + `_render_template` — still no external
   calls, verify output against real `Lead`/`Client` rows in the dev DB.
4. Phase 3, `_drive_service`/`_find_or_create_client_folder`/`_create_doc` —
   the one genuinely new external integration; verify against a real Shared
   Drive folder (or human-shared folder) with the service account before
   wiring anything downstream, same "verify the integration in isolation
   first" order Module 5 used for `calendar_service.py`.
5. `generate_for_step` + the `setup_api.py` wiring — test by moving a real
   client through a real step transition and confirming a Doc appears in
   Drive and the `deliverables` row gets `generated_at`/`drive_link`.
6. `retry_pending` + `run_daily_orchestration` wiring — verify by manually
   leaving a pending row (simulate a Drive failure) and confirming the daily
   task completes it.
7. `generate_weekly_reports` + `run_weekly_status_reports` + beat entry.
8. `google_sheets_service.py` column, then Phase 5 frontend last (defer if
   time-boxed — nothing in FR-6.1–6.4 strictly requires it).

Exit criteria, per SDD §8.1: "Step-transition event produces a correctly
populated Drive document." Test this manually against a real client + real
Drive folder in staging before considering Module 6 done — don't rely on unit
tests alone for the service-account/Drive-API integration surface.
