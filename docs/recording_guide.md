# CEO Demo Recording Guide

Purpose: record a walkthrough of ArcAgent for the CEO that shows every module
working, including the ones that normally only fire on a schedule (daily
07:00 orchestration, 30-min meeting watcher, hourly hold check, weekly
monitor/status jobs). Those are triggered on demand with
`scripts/trigger_task.py` instead of waiting for real time to pass.

## Cast

- **Software account** — the Gmail inbox connected to ArcAgent via
  `/api/email/oauth/start`. This is the account Module 2 (triage) and
  Module 5 (calendar/meetings) act *from* — it's the "operations inbox."
- **Lead account** — your second Gmail account. Plays an outside contact:
  a cold lead first, then (after you move it through the pipeline) a client.

## One-time setup before recording

1. `docker compose up` — starts Postgres + Redis. The trigger script calls
   task functions directly in-process, so you do **not** need a running
   Celery worker or beat for this demo — just the database.
2. Connect the software account's Gmail via the app's normal OAuth flow if
   not already connected.
3. Set `SUPER_ADMIN_EMAIL` in `.env` to whichever inbox you want the daily
   digest email to land in (your own address, or the CEO's, for the payoff
   shot in Act 5).
4. Have both Gmail accounts and the ArcAgent dashboard open in tabs, ready
   to switch between.

## The trigger script

`scripts/trigger_task.py` runs a scheduled job's function immediately,
bypassing its Celery beat schedule. Run these from the repo root with your
`.env`/venv active:

```bash
python scripts/trigger_task.py daily            # the 07:00 orchestration (email sync, alerts, tier scoring, digest, ...)
python scripts/trigger_task.py calendar          # the 30-min meeting-brief + notes-scan watcher
python scripts/trigger_task.py hold_reminders     # the hourly stale-hold check
python scripts/trigger_task.py weekly_monitor     # the weekly competitor price/stock re-scrape
python scripts/trigger_task.py weekly_status      # the weekly client status reports
python scripts/trigger_task.py all                # runs all five, in schedule order
```

## Recording flow — 6 acts, ~10-15 min total

### Act 1 — Email Triage (live, real-time, no script needed)

1. From the **lead account**, send a cold email to the software account —
   e.g. "Hi, interested in your services, can we set up a call?"
2. In `/triage`, hit "Sync Now" (or wait — it also auto-polls every 15s).
3. Show: the email gets classified LEAD → a Lead is auto-created in
   `/pipeline` (Module 4) with a tier score and briefing card.
4. Optional: send a second email from an automated-looking address (e.g.
   anything with `no-reply@` in it) and show it does **not** get an
   auto-drafted reply — this is the vendor/noise classification fix.

*Why Act 1 matters for later acts:* the lead's email now exists in the CRM
and has at least one email on file — both are needed for Act 4 (Meetings)
to have something to match against and summarize.

### Act 2 — Competitor Intelligence (live)

1. `/intelligence` → add or reuse a tracked site → click **Extract**.
2. Show the live status/log while it runs, then the resulting product
   price/stock snapshot.

### Act 3 — Pipeline & Deliverables (live, instant, no waiting)

1. In `/pipeline`, move your lead through stages to **Closed-Won** →
   auto-converts to a Client.
2. Move the new Client to **Pre-Client Onboarding**. This triggers Module 6
   synchronously — no schedule involved.
3. Check `/deliverables` — the generated document appears with a live
   Drive link within seconds. This is the easiest "looks time-based"
   feature to demo, because it's actually event-triggered, not scheduled.

### Act 4 — Meetings (see the detailed walkthrough below)

```bash
python scripts/trigger_task.py calendar
```

Run this once to send the upcoming-meeting brief, and a second time later
to process post-meeting notes. Full step-by-step is in the dedicated
section below — read that before recording this act.

### Act 5 — Daily Orchestration + Digest (the payoff shot)

```bash
python scripts/trigger_task.py daily
```

Narrate the terminal output while it runs — this is your chance to walk
through the whole 13-step sequence live (email sync, tier scoring, ClickUp
sync, dormant check, draft audit, Sheets export, digest). Then switch to
the `SUPER_ADMIN_EMAIL` inbox and show the digest email that just arrived.

### Act 6 — Weekly jobs (optional, quick)

```bash
python scripts/trigger_task.py weekly_monitor
python scripts/trigger_task.py weekly_status
```

Show the resulting product re-check / status report doc, or skip this act
if you're short on time — it's the least novel after Acts 2 and 3.

## Understanding the Meetings demo in detail

Module 5 is one Celery task (`run_calendar_watcher`) that does **two
separate jobs** every time it runs. Both jobs only look at the calendar of
whichever Gmail account is connected to ArcAgent (the **software account**)
— not any calendar belonging to the lead.

### Job A: sending the "upcoming meeting" brief

1. It asks Google Calendar (on the software account) for events starting
   within the next 30 minutes.
2. For each event, it looks at the event's **attendees** and checks if any
   attendee's email address matches an existing Lead or Client in the CRM.
   This is why Act 1 has to happen first — if the lead's email isn't
   already in the CRM, the event is skipped entirely, silently.
3. If it matches, it creates a `Meeting` record (once — keyed by the
   calendar event's ID) and composes a brief: the contact's pipeline
   stage, when you last emailed them, any open action items, and 3-5 AI
   "talking points" generated from your last 5 emails with them (this is
   why having an email already on file from Act 1 makes the demo look
   better — with zero email history the talking points section is empty).
4. It emails that brief — a real send, not a draft — to the **event's
   organizer** (falls back to the software account's own address if the
   event has no organizer field). It does **not** email the lead. The
   brief is a private prep note for whoever's about to take the meeting.
5. It's deduplicated: once a brief has been sent for a given calendar
   event, running the task again will not send a second one for that same
   event.

**To demo this part:**
1. On the software account's own Google Calendar, create a new event
   starting about 5 minutes from now.
2. Add the lead account's email address as a guest/attendee on the event
   (must be invited as an attendee, not just mentioned in the title).
3. Run `python scripts/trigger_task.py calendar`.
4. Check the software account's inbox for "Meeting brief: ...", and check
   `/meetings` in the app — the meeting now shows "Brief sent".

### Job B: scanning past meetings for follow-up notes

In the same task run, it separately looks at every `Meeting` record
already saved in the database whose end time has passed and hasn't been
processed for notes yet. For each one:

1. It searches your synced emails for a message received within a
   window after the meeting ended (default 24 hours) whose subject or
   sender name matches a pattern like "notes", "recap", or "summary".
2. If it finds one, AI extracts a list of action items from that email's
   text.
3. Each action item is pushed to ClickUp as a new task titled
   `[MEETING FOLLOW-UP] <contact>: <item>`.
4. The meeting is marked as notes-processed either way, so it's never
   scanned twice.

**Important:** a meeting can only be picked up by Job B if it already has
a `Meeting` record — and that record only gets created by Job A, while the
event was still upcoming. You can't demo Job B on a calendar event that
already happened before you ever ran the trigger script once.

**To demo this part (continuing right after Job A above):**
1. Make the demo event short — e.g. end time 2-3 minutes after start —
   so you don't have to wait long for it to be "in the past."
2. From the lead account (or by sending yourself an email on the software
   account), send an email with "notes" somewhere in the subject, e.g.
   "Meeting notes — follow up items", mentioning a couple of concrete
   action items in the body.
3. Sync that email into the app — either hit "Sync Now" on `/triage`, or
   just run `python scripts/trigger_task.py daily` (its first step syncs
   the inbox too). The notes email has to exist as a message in the app's
   database before Job B can find it; a `calendar` run alone doesn't fetch
   new email.
4. Wait until real time has passed the event's end time.
5. Run `python scripts/trigger_task.py calendar` again. This time it finds
   the ended meeting, matches your notes email, extracts action items, and
   pushes them to ClickUp — check ClickUp, or `/meetings` where the entry
   now shows "Notes scanned".

### Common gotchas

- Attendee email on the calendar event must match the Lead/Client email in
  the CRM **exactly** — a typo or a different address (e.g. a personal vs.
  work alias) means Job A silently skips the event.
- The brief goes to the event organizer, which is normally you/the
  software account — don't expect it in the lead account's inbox.
- If ClickUp isn't configured (`CLICKUP_API_KEY`/`CLICKUP_LIST_ID` unset),
  Job B still runs and marks the meeting processed, it just can't push the
  follow-up task anywhere — check the terminal log instead.
