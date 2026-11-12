# Module 4 — New Lead Classification: Implementation Plan

Companion to `docs/module3_status_and_plan.md`. Governs the next phase of work:
finishing Module 4 (SRS §3.2 FR-4.1–4.6, SDD §3.2/§3.5) on top of the Module 3
work already merged.

## 1. Current state

`backend/lead_intake.py` (built during the Module 3 Phase B seam-closing work)
is a **minimal stub**, not full Module 4. It already covers:

- Lead creation on a `match_crm_entity` miss (called from
  `module2_service.import_email_batch`, gated on `category == "LEAD"`).
- FR-4.2 — initial score via the shared `backend/tier_scoring.py::score()`.
- FR-4.4 — initial pipeline stage (`Contacted` if reply-to-outreach,
  `New Referral` if unsolicited), via `_is_reply_to_outreach()`.
- FR-4.6 — immediate alert on an initial Tier ≥ 2 score, via
  `notification_api.create_notification`.

Gaps against the SRS/SDD, closed by this plan:

- **FR-4.1** — no extraction of company/product type/market/message intent.
  Only `sender_name`/`sender_email` (already on the triggering `EmailMessage`)
  are used.
- **FR-4.3** — no Warm/Cold/Referral classification. The stub only derives
  `pipeline_stage`, which is a different field (FR-4.4) — SRS defines these as
  two separate requirements and the stub conflates them.
- **FR-4.5** — pipeline record creation is done; the "one-page briefing card"
  half of FR-4.5 is not.
- **Alert audit trail** — `models.py::Alert`'s own docstring says it's the
  audit trail for "every alert Module 3/4/5 raises," and SDD §4 lists
  `alerts` as written by Module 3, 4, *and* 5. `_raise_new_lead_alert()`
  currently only calls `create_notification` — it never writes an `Alert`
  row, so Module 4's alerts are invisible to that audit trail. Module 3's
  `clickup_service.py` already establishes the pattern this should follow.

## 2. Design decisions (defaults set now, not blocking)

These resolve real gaps in the SRS/SDD itself — per direction, gaps get
closed pragmatically as the app is built, not left pending:

1. **LLM provider: Groq**, matching the pattern already established in
   `module2_service.py` (`_call_groq_classification`, `_call_groq_drafting`),
   not the SDD's literal "Claude API." This is a known, temporary divergence
   — Groq is the provider for the current testing phase; a later swap to
   Claude only touches the client construction + model name inside the one
   new function that calls it (same seam Module 2 would need). No abstraction
   layer is being added ahead of that swap — that would be speculative for a
   single call site.
2. **Warm/Cold/Referral is a new column** (`lead_classification`), independent
   of `pipeline_stage`. FR-4.3 (classification) and FR-4.4 (stage) are
   separate requirements in the SRS; they happen to share the same underlying
   reply-vs-unsolicited signal for two of three cases, but Referral needs an
   extra signal (see §4.2) that stage assignment doesn't need.
3. **Briefing card is a DB text column** (`briefing_card`, markdown),
   surfaced via the Tier-2+ notification and a new pipeline UI detail view —
   not a Drive document. Filing formatted documents to Drive is Module 6's
   job (SDD §3.4); Module 4's card is for the immediate alert / at-a-glance
   review, not an archived deliverable.
4. **FR-4.6 alerts now also write an `Alert` row**, `entity_type="LEAD"`,
   `alert_type="NEW_LEAD_TIER2"`, alongside the existing notification — for
   parity with how Module 3 already does alert bookkeeping, and because the
   `Alert` model's own docstring commits to this.
5. **Extraction failure is fail-soft**, consistent with the FR-O.2 contract
   already used everywhere else: if Groq is unavailable or over quota, lead
   creation still proceeds with `product_type`/`market`/`message_intent` left
   `NULL` and `lead_classification` falling back to Warm/Cold from the
   existing reply heuristic alone (Referral is never guessed without the LLM
   signal — it requires evidence, so its absence just means "not detected,"
   not "guessed wrong").

## 3. Phase 1 — schema

New Alembic migration, chained after `3c8e5a0f2d91` (the alerts/proposals/
deliverables migration), adding to `leads`:

| Column | Type | Notes |
|---|---|---|
| `product_type` | String, nullable | FR-4.1 |
| `market` | String, nullable | FR-4.1 |
| `message_intent` | String, nullable | FR-4.1 |
| `lead_classification` | String, nullable | FR-4.3 — `Warm` / `Cold` / `Referral` |
| `briefing_card` | Text, nullable | FR-4.5 |

Mirror the same additions onto `models.py::Lead`. No changes to `clients`,
`alerts`, or any other table — this phase is additive-only, consistent with
SDD §4's "none of the existing tables are modified" principle.

## 4. Phase 2 — `backend/lead_extractor.py` (new)

One new module, modeled directly on `module2_service.py`'s existing Groq
call pattern (reuses `_groq_clients()`-equivalent client construction,
`_extract_json`-equivalent parsing, and the same
`check_and_increment_daily_llm_usage` quota gate — do not introduce a second,
divergent LLM-calling convention).

### 4.1 Single extraction call

```
extract(record: EmailRecord) -> dict | None
```

One structured-JSON prompt, covering FR-4.1 and FR-4.3 together (one call,
not two, to conserve quota — same reasoning `module2_service.py` already
applies by combining classification concerns per call):

```json
{
  "company": "string or null",
  "product_type": "string or null",
  "market": "string or null",
  "message_intent": "one sentence",
  "referral_mentioned": true,
  "referral_source": "string or null",
  "classification": "Warm" | "Cold" | "Referral"
}
```

The prompt is given the reply-heuristic result (`is_reply`) as context so
the model doesn't have to re-derive it, and is instructed:
`Warm` if `is_reply` is true; else `Referral` if the message names an
existing client/contact as the reason for reaching out; else `Cold`.

On any failure (quota exhausted, malformed JSON, API error): return `None`.
Caller handles the fallback (§2.5).

## 5. Phase 3 — briefing card

Folded into the same extraction call rather than a second LLM round-trip:
add a `"briefing_card"` key to the JSON schema above — 3-5 line markdown
covering who they are, what they want, and the classification/score context.
`lead_intake.py` writes it straight to `Lead.briefing_card`; no separate
composer module needed at this scale (a dedicated `BriefComposer`-style
component, per SDD §3.3's Module 5 design, would be over-structuring a
single-field write for Module 4).

If extraction fails, `briefing_card` stays `NULL` — the Tier-2+ notification
still fires (§6), just without the card body.

## 6. Phase 4 — wire into `lead_intake.py`

`maybe_create_lead_from_email`:

1. Compute `is_reply` (existing `_is_reply_to_outreach`) — unchanged, still
   drives `pipeline_stage` per FR-4.4.
2. Call `lead_extractor.extract(record, is_reply=is_reply)`.
3. Populate `product_type`, `market`, `message_intent`, `briefing_card` from
   the result (or `None`s on failure).
4. Derive `lead_classification`:
   - extraction succeeded → use its `classification` field directly.
   - extraction failed → `"Warm"` if `is_reply` else `"Cold"` (never
     `"Referral"` without LLM evidence — see §2.5).
5. Score and create the `Lead` row as today, now including the new columns.
6. `_raise_new_lead_alert` (FR-4.6), extended to also insert an `Alert` row
   (`entity_type="LEAD"`, `entity_id=lead.id`, `alert_type="NEW_LEAD_TIER2"`)
   before/alongside the `create_notification` call, matching Module 3's
   pattern in `clickup_service.py`.

No changes to `module2_service.py`'s call site or to the orchestration
folding in `backend/tasks.py` — Module 4 still runs inline per-message
during the email scan, which is the integration point Module 3 Phase B
already established and remains correct.

## 7. Phase 5 — frontend

`web/app/pipeline/page.jsx` currently has no lead-detail view — it's a
stage-column board of cards only, no modal. Add one:

- A click handler on each lead card opens a detail view using the existing
  (currently unused) `web/app/components/Modal.jsx`.
- Shows: company/contact, `product_type`, `market`, `message_intent`,
  `lead_classification`, tier/score, and the rendered `briefing_card` text.
- Read-only for this phase — no new write endpoints needed; `GET
  /api/setup/contacts/leads` (existing) already returns full `Lead` rows once
  the new columns exist, so no backend route changes are required here.

## 8. Explicitly out of scope

- Swapping Groq → Claude — deferred until that's actually decided; the seam
  in §2.1/§4 is what makes that swap small when it happens.
- Any change to Module 5/6 (`meetings` table, calendar briefs, deliverable
  templates) — untouched by this plan.
- Re-scoring or re-classifying a lead after creation — FR-4.1–4.6 are all
  "on first contact" requirements; ongoing re-scoring is already covered by
  Module 3's `tier_scoring.rescore_all_clients` for *clients*, and there is
  no SRS requirement to re-run lead extraction/classification later.

## 9. File-level summary

| File | Change |
|---|---|
| `db/alembic/versions/<new>_add_lead_extraction_fields.py` | new migration, chained after `3c8e5a0f2d91` |
| `backend/models.py` | `Lead` gains 5 columns (§3) |
| `backend/lead_extractor.py` | new — Groq extraction+classification+card call |
| `backend/lead_intake.py` | call extractor, populate new fields, derive `lead_classification`, write `Alert` row on FR-4.6 |
| `web/app/pipeline/page.jsx` | lead detail modal (reads new fields) |
