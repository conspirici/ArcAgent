import logging
from datetime import datetime, timezone

from backend.app.core.celery_app import celery_app

logger = logging.getLogger(__name__)


def _match_meeting_entity(event: dict, db_session) -> tuple[str, int] | None:
    """Module 5 (design decision #6): resolves an event's attendees to a
    Lead/Client via Module 2's existing match_crm_entity, restricted to those
    two kinds — CrmEntity matches (VENDOR/INTERNAL) aren't meeting subjects."""
    from backend.app.modules.email.repository import match_crm_entity

    for attendee_email in event.get("attendees") or []:
        entity = match_crm_entity(sender_email=attendee_email, kinds=["LEAD", "CLIENT"], session=db_session)
        if entity:
            return entity["kind"], int(str(entity["id"]).split("-", 1)[1])
    return None


def _push_notes_items_to_clickup(meeting, items: list[str], db_session) -> None:
    """FR-5.5: pushes NotesScanner action items to ClickUp, reusing the
    existing create-task helper rather than reimplementing it."""
    from backend.app.core.settings import settings
    from backend.app.modules.pipeline.clickup import _create_task
    from backend.app.core.models import Lead, Client

    api_key = getattr(settings, "clickup_api_key", None)
    list_id = getattr(settings, "clickup_list_id", None)
    if not api_key or not list_id:
        logger.warning("Module 5: CLICKUP_API_KEY/LIST_ID not set — skipping notes task creation.")
        return

    entity_model = Lead if meeting.entity_type == "LEAD" else Client
    entity = db_session.get(entity_model, meeting.entity_id)
    label = (entity.company_name or entity.contact_name or entity.email) if entity else f"{meeting.entity_type}-{meeting.entity_id}"

    for item in items:
        _create_task(
            list_id, api_key,
            name=f"[MEETING FOLLOW-UP] {label}: {item[:80]}",
            description=(
                f"Auto-extracted from post-meeting notes for {label} "
                f"(meeting {meeting.calendar_event_id}).\n\n{item}"
            ),
            priority=3,
        )


# Friendly names for the daily run's jobs, as the bell shows them.
DAILY_TASK_LABELS = {
    "email_scan": "Email scan",
    "pipeline_stage_update": "Pipeline stage update",
    "clickup": "ClickUp follow-up sync",
    "tier_rescore": "Client tier scoring",
    "dormant_check": "Dormant client check",
    "draft_audit": "Draft audit",
    "calendar_meeting_prep": "Meeting prep",
    "deliverable_retry": "Deliverable retry",
    "sheets": "Google Sheets sync",
    "digest_delivery": "Daily digest",
}


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _notify_daily_results(results: dict) -> None:
    """Bell items for the daily run: one per job that turned up something to
    act on (linking to where to act on it), then one summary of the whole
    run so it's visible that it ran, what was skipped and what failed.
    Jobs that already raise their own notifications (new emails, new leads,
    tier changes, generated deliverables) aren't repeated here."""
    from backend.app.modules.notifications.service import create_notification

    def ok(key: str) -> dict:
        value = results.get(key)
        return value if isinstance(value, dict) and "error" not in value and not value.get("skipped") else {}

    advanced = ok("pipeline_stage_update").get("leads_advanced") or 0
    if advanced:
        create_notification(
            title=f"{_plural(advanced, 'lead')} moved to Contacted",
            message="They replied, so they were moved out of New Referral." if advanced > 1
            else "The lead replied, so it was moved out of New Referral.",
            type="PIPELINE_UPDATE",
            action_url="/pipeline",
        )

    followups = ok("clickup").get("tasks_created") or 0
    if followups:
        create_notification(
            title=f"{_plural(followups, 'pipeline follow-up')} to do",
            message="Stalled leads or overdue client steps were found. A ClickUp task was created for each.",
            type="PIPELINE_ALERT",
            action_url="/pipeline",
        )

    dormant = ok("dormant_check").get("clients_flagged") or 0
    if dormant:
        create_notification(
            title=f"{_plural(dormant, 'client')} gone quiet",
            message="No email from them in a while. Worth reaching out.",
            type="CLIENT_DORMANT",
            action_url="/pipeline",
        )

    stale_drafts = ok("draft_audit").get("drafts_flagged") or 0
    if stale_drafts:
        create_notification(
            title=f"{_plural(stale_drafts, 'draft')} waiting too long",
            message="Reply drafts have been pending review for a while and were labeled Send, Hold or Delete.",
            type="DRAFT_AUDIT",
            action_url="/triage",
        )

    meetings = ok("calendar_meeting_prep").get("meetings_upserted") or 0
    if meetings:
        create_notification(
            title=f"{_plural(meetings, 'new meeting')} with leads or clients",
            message="Found on your calendar for the next 7 days. A prep brief is emailed before each one.",
            type="MEETINGS_FOUND",
            action_url="/meetings",
        )

    retry = ok("deliverable_retry")
    retry_failed = (retry.get("attempted") or 0) - (retry.get("completed") or 0)
    if retry_failed > 0:
        create_notification(
            title=f"{_plural(retry_failed, 'deliverable')} still failing",
            message="Retried in the daily run but still couldn't be generated. Open Deliverables to see why.",
            type="DELIVERABLE_FAILED",
            action_url="/deliverables",
        )

    # The summary: what ran, what was skipped, what failed.
    done, skipped, failed = [], [], []
    for key, label in DAILY_TASK_LABELS.items():
        value = results.get(key)
        if not isinstance(value, dict):
            continue
        account_errors = [a for a in (value.get("accounts") or {}).values() if isinstance(a, dict) and "error" in a]
        if "error" in value or account_errors:
            failed.append(label)
        elif value.get("skipped"):
            skipped.append(label)
        else:
            done.append(label)

    details = []
    sheets = ok("sheets")
    if sheets:
        details.append(
            f"Google Sheet updated ({_plural(sheets.get('leads_synced') or 0, 'lead')}, "
            f"{_plural(sheets.get('clients_synced') or 0, 'client')})."
        )
    digest = ok("digest_delivery")
    if digest:
        sent = (1 if digest.get("ops_digest_sent") else 0) + (digest.get("team_digests_sent") or 0)
        details.append(f"{_plural(sent, 'digest email')} sent.")
    if skipped:
        details.append(f"Not set up, so skipped: {', '.join(skipped)}.")
    if failed:
        details.append(f"Failed: {', '.join(failed)}. The details are in the server logs.")

    create_notification(
        title="Daily run finished" if not failed else f"Daily run finished with {_plural(len(failed), 'problem')}",
        message=" ".join([f"{len(done)} of {len(done) + len(skipped) + len(failed)} jobs ran.", *details]),
        type="DAILY_RUN_FAILED" if failed else "DAILY_RUN",
        action_url="/pipeline",
    )


@celery_app.task
def run_daily_orchestration():
    """
    Executes the SDD §5 / FR-O.1 daily orchestration sequence, in the fixed
    order the SRS specifies: email scan, contact matching, new-lead
    classification, pipeline stage update, client-process check, tier
    re-scoring, dormant check, draft audit, e-commerce monitor run,
    calendar/meeting prep, data sync, digest delivery.

    FR-O.2 (fail soft): each task's failure is logged and the task is
    skipped; the run always continues to the next one. All twelve are
    listed here explicitly — several share one call site (e.g. contact
    matching/new-lead classification fold into the email scan; pipeline
    stage update/client-process check fold into the ClickUp sync) — so the
    full contract is visible and testable in one place instead of implicit
    in however many try/excepts happen to exist. SDD §7: the run itself is
    logged as an `orchestration_runs` row (started/finished/status/
    results_json), not just via `logger.info`.
    """
    logger.info("Starting daily orchestration run")
    results: dict[str, dict] = {}

    # SDD §7 / Design decision #1: a structured log row for the whole run,
    # distinct from the per-task sessions each run_task(...) call opens
    # internally — this is the one thing digest_delivery (the last task)
    # needs to exist before it can run.
    from backend.app.core.database import get_session as _get_orchestration_session
    from backend.app.core.models import OrchestrationRun

    orchestration_session = next(_get_orchestration_session())
    orchestration_run = OrchestrationRun(
        run_type="daily", started_at=datetime.now(timezone.utc), status="running",
    )
    orchestration_session.add(orchestration_run)
    orchestration_session.commit()

    def run_task(key: str, fn) -> None:
        try:
            results[key] = fn()
            logger.info("Daily orchestration task '%s': %s", key, results[key])
        except Exception as exc:
            logger.error("Daily orchestration task '%s' failed: %s", key, exc, exc_info=True)
            results[key] = {"error": str(exc)}

    # 1. Email scan — sync every active, sync-enabled Gmail account.
    #    2. Contact matching and 3. new-lead classification both happen inline
    #    per message during this scan (module2_service.import_email_batch calls
    #    match_crm_entity, then backend.app.modules.leads.intake.maybe_create_lead_from_email
    #    on a miss) — they have no separate entry point to call on their own.
    def _email_scan() -> dict:
        from backend.app.modules.email.repository import list_email_accounts
        from backend.app.modules.email.service import sync_gmail_account

        per_account = {}
        for account in list_email_accounts():
            if not account.get("active") or not account.get("sync_enabled"):
                continue
            try:
                per_account[account["id"]] = sync_gmail_account(account["id"])
            except Exception as exc:
                logger.error("Email scan failed for account %s: %s", account["id"], exc, exc_info=True)
                per_account[account["id"]] = {"error": str(exc)}
        return {"accounts": per_account}

    run_task("email_scan", _email_scan)
    results["contact_matching"] = {"status": "folded_into_email_scan"}
    results["new_lead_classification"] = {"status": "folded_into_email_scan"}

    # 4. Pipeline stage update — advances New Referral leads on a reply
    #    signal (docs/gap_closure_plan.md Phase 1); runs before the ClickUp
    #    sync so a lead promoted this run doesn't also get a stale
    #    new_referral_stalled alert in the same run.
    from backend.app.modules.pipeline.clickup import advance_stage_from_activity
    run_task("pipeline_stage_update", advance_stage_from_activity)

    # 5. Client-process check (Client StepEngine: FR-3.11 step-overdue rules) and
    #    the remaining Lead stall/timer rules (FR-3.3, 3.5, 3.6, 3.8) are both
    #    produced by the one ClickUp sync call (FR-3.16).
    from backend.app.modules.pipeline.clickup import sync_overdue_tasks
    run_task("clickup", sync_overdue_tasks)
    results["client_process_check"] = {"status": "handled_by_clickup_task"}

    # 6. Tier re-scoring (FR-T.2) — re-score every active client, alert on tier change.
    from backend.app.modules.pipeline.tier_scoring import rescore_all_clients
    run_task("tier_rescore", rescore_all_clients)

    # 7. Dormant check — Clients with no inbound email activity in
    #    dormant_client_days (Module 3's "no activity at all" gap; Leads
    #    already have FR-3.3's per-stage stall check).
    from backend.app.modules.pipeline.clickup import check_dormant_clients
    run_task("dormant_check", check_dormant_clients)

    # 8. Draft audit — EmailDrafts left PENDING longer than draft_audit_stale_hours
    #    get a rule-based SEND/HOLD/DELETE/REVIEW label and an alert.
    from backend.app.modules.email.service import audit_stale_drafts
    run_task("draft_audit", audit_stale_drafts)

    # 9. E-commerce monitor run — implemented, but scheduled weekly (Sunday 03:00,
    #    backend.app.modules.orchestration.tasks.run_weekly_product_monitor) rather than daily as FR-O.1
    #    specifies. Flagged divergence, not changed here — the monitor cadence is
    #    a product decision, not something to silently alter from this task list.
    results["ecommerce_monitor"] = {
        "status": "scheduled_separately",
        "note": "runs weekly (Sunday 03:00) via run_weekly_product_monitor, not daily per FR-O.1",
    }

    # 10. Calendar/meeting prep (FR-5.1, SDD §5 task #10) — 7-day-ahead pull,
    #     upserting a Meeting row per matched event without generating a brief
    #     yet (that happens later via run_calendar_watcher when the meeting is
    #     actually <=30 min away — SDD §5 footnote on same-day timing precision).
    def _calendar_meeting_prep() -> dict:
        from backend.app.core.database import get_session as get_module1_session
        from backend.app.modules.email.repository import list_email_accounts
        from backend.app.core.models import Meeting
        from backend.app.modules.meetings import calendar as calendar_service

        session = next(get_module1_session())
        try:
            accounts = [a for a in list_email_accounts() if a.get("active")]
            upserted = 0
            for account in accounts:
                events = calendar_service.list_upcoming_events(account, days_ahead=7)
                for event in events:
                    entity = _match_meeting_entity(event, session)
                    if not entity:
                        continue
                    entity_type, entity_id = entity

                    meeting = session.query(Meeting).filter(Meeting.calendar_event_id == event["event_id"]).first()
                    starts_at = calendar_service.parse_event_datetime(event.get("start"))
                    ends_at = calendar_service.parse_event_datetime(event.get("end"))
                    if meeting:
                        meeting.organizer_email = event.get("organizer_email") or meeting.organizer_email
                        meeting.starts_at = starts_at or meeting.starts_at
                        meeting.ends_at = ends_at or meeting.ends_at
                    else:
                        if not starts_at:
                            continue
                        session.add(Meeting(
                            calendar_event_id=event["event_id"],
                            entity_type=entity_type,
                            entity_id=entity_id,
                            organizer_email=event.get("organizer_email"),
                            starts_at=starts_at,
                            ends_at=ends_at,
                        ))
                        upserted += 1
            session.commit()
            return {"accounts_checked": len(accounts), "meetings_upserted": upserted}
        finally:
            session.close()

    run_task("calendar_meeting_prep", _calendar_meeting_prep)

    # Module 6 deliverable retry — not one of the SDD's literal 12 daily
    # tasks (Module 6 is event-triggered off Module 3 step transitions, see
    # docs/module6_dev_plan.md Design decision #6), but SDD §6's Drive
    # failure-handling row ("leave deliverable generation pending and retry
    # next run") needs a "next run" to hook — this is it. Runs before the
    # sheets sync below so a completed retry's drive_link makes today's sync.
    from backend.app.modules.deliverables.generator import retry_pending
    run_task("deliverable_retry", retry_pending)

    # 11. Data sync — overwrite Pipeline and Clients tabs in the Google Sheet (FR-3.15).
    from backend.app.modules.pipeline.sheets import sync_crm_to_sheets
    run_task("sheets", sync_crm_to_sheets)

    # 12. Digest delivery — the one task that needs the current run's
    #     OrchestrationRun row (it links back to it in the ops digest footer),
    #     so it runs last, after that row already exists.
    from backend.app.modules.notifications.digest import run_digest_delivery
    run_task("digest_delivery", lambda: run_digest_delivery(orchestration_run, orchestration_session))

    logger.info("Daily orchestration run complete: %s", results)

    orchestration_run.finished_at = datetime.now(timezone.utc)
    orchestration_run.status = (
        "partial_failure" if any("error" in v for v in results.values() if isinstance(v, dict)) else "success"
    )
    orchestration_run.results_json = results
    orchestration_session.commit()
    orchestration_session.close()

    try:
        _notify_daily_results(results)
    except Exception as exc:
        logger.error("Daily orchestration notifications failed: %s", exc, exc_info=True)

    return results

@celery_app.task
def run_calendar_watcher():
    """
    FR-5.2: short-interval check for same-day meetings — finds events
    starting within 30 minutes, matches attendees to a Lead/Client, and
    generates + emails a meeting brief once per event (brief_generated_at is
    the dedup key). Also runs FR-5.5's NotesScanner for any meeting whose
    end time has passed and hasn't been notes-processed yet; reusing this
    30-min beat task instead of adding a second one keeps the schedule
    simple (docs/module5_dev_plan.md §6.1).

    Not wrapped by run_daily_orchestration's run_task() fail-soft helper, so
    it needs its own try/except (design decision #7).
    """
    logger.info("Running short-interval calendar check")
    from backend.app.core.database import get_session as get_module1_session
    from backend.app.modules.email.repository import list_email_accounts
    from backend.app.core.models import Meeting
    from backend.app.modules.meetings import calendar as calendar_service
    from backend.app.modules.meetings import brief as meeting_brief

    session = next(get_module1_session())
    try:
        try:
            accounts = [a for a in list_email_accounts() if a.get("active")]
            for account in accounts:
                events = calendar_service.list_events_starting_soon(account, within_minutes=30)
                for event in events:
                    if not event.get("event_id"):
                        continue
                    entity = _match_meeting_entity(event, session)
                    if not entity:
                        continue
                    entity_type, entity_id = entity

                    meeting = session.query(Meeting).filter(Meeting.calendar_event_id == event["event_id"]).first()
                    if meeting and meeting.brief_generated_at:
                        continue
                    if not meeting:
                        starts_at = calendar_service.parse_event_datetime(event.get("start")) or datetime.now(timezone.utc)
                        meeting = Meeting(
                            calendar_event_id=event["event_id"],
                            entity_type=entity_type,
                            entity_id=entity_id,
                            organizer_email=event.get("organizer_email"),
                            starts_at=starts_at,
                            ends_at=calendar_service.parse_event_datetime(event.get("end")),
                        )
                        session.add(meeting)
                        session.commit()

                    brief = meeting_brief.compose_brief(entity_type, entity_id, event, session)
                    if brief is None:
                        continue
                    organizer_email = event.get("organizer_email") or account["email_address"]
                    if meeting_brief.send_brief_email(account, organizer_email, event, brief):
                        meeting.brief_generated_at = datetime.now(timezone.utc)
                        session.commit()
                        # The brief itself is only ever emailed — nothing surfaced
                        # in-app before, so there was no way to see "a brief went
                        # out" short of checking your inbox or the per-contact
                        # modal buried in /pipeline.
                        from backend.app.modules.notifications.service import create_notification
                        create_notification(
                            title=f"Meeting brief sent: {brief.get('entity_label') or 'Upcoming meeting'}",
                            message=f"Prep brief emailed to {organizer_email} for the meeting starting {event.get('start')}.",
                            type="MEETING_BRIEF",
                            action_url="/meetings",
                        )

            pending_notes = (
                session.query(Meeting)
                .filter(
                    Meeting.ends_at.isnot(None),
                    Meeting.ends_at < datetime.now(timezone.utc),
                    Meeting.notes_processed_at.is_(None),
                )
                .all()
            )
            for meeting in pending_notes:
                items = meeting_brief.scan_for_notes(meeting, session)
                if items:
                    _push_notes_items_to_clickup(meeting, items, session)
                    from backend.app.modules.notifications.service import create_notification
                    create_notification(
                        title="Meeting follow-ups extracted",
                        message=f"{len(items)} follow-up task(s) pushed to ClickUp from post-meeting notes.",
                        type="MEETING_FOLLOWUP",
                        action_url="/meetings",
                    )
                meeting.notes_processed_at = datetime.now(timezone.utc)
                session.commit()
        except Exception as exc:
            logger.error("Calendar watcher failed: %s", exc, exc_info=True)
    finally:
        session.close()

@celery_app.task
def run_weekly_status_reports():
    """
    FR-6.4: generates a weekly status report for every active (non-paused)
    client, every Monday. Not wrapped by run_daily_orchestration's run_task()
    fail-soft helper, so it needs its own try/except (same pattern as
    run_calendar_watcher / run_weekly_product_monitor).
    """
    logger.info("Running weekly status report generation")
    from backend.app.modules.deliverables.generator import generate_weekly_reports

    from backend.app.modules.notifications.service import create_notification

    # Each report that is generated raises its own "Deliverable ready" item;
    # only the ones that didn't make it need one here.
    try:
        result = generate_weekly_reports()
        logger.info("Weekly status reports: %s", result)
        failed = (result.get("attempted") or 0) - (result.get("completed") or 0)
        if failed > 0:
            create_notification(
                title=f"{_plural(failed, 'weekly report')} couldn't be generated",
                message="They stay pending and are retried in tomorrow's daily run. Open Deliverables to see why.",
                type="DELIVERABLE_FAILED",
                action_url="/deliverables",
            )
    except Exception as exc:
        logger.error("Weekly status report generation failed: %s", exc, exc_info=True)
        create_notification(
            title="Weekly status reports failed",
            message="This week's client reports weren't generated. The details are in the server logs.",
            type="DELIVERABLE_FAILED",
            action_url="/deliverables",
        )


@celery_app.task
def check_hold_reminders():
    from backend.app.core.database import get_session
    from backend.app.core.models import EmailMessage
    from backend.app.modules.notifications.service import create_notification
    from datetime import datetime, timedelta, timezone
    
    logger.info("Checking for hold reminders...")
    session = next(get_session())
    threshold = datetime.now(timezone.utc) - timedelta(hours=24)
    
    held_emails = session.query(EmailMessage).filter(
        EmailMessage.status == 'HOLD',
        EmailMessage.updated_at <= threshold
    ).all()
    
    for email in held_emails:
        create_notification(
            title="Action Required: Held Email",
            message=f"An email from {email.sender_name or email.sender_email} has been on hold for over 24 hours.",
            type="HOLD_REMINDER",
            action_url="/triage"
        )
        # Update timestamp to avoid spamming the reminder every hour
        email.updated_at = datetime.now(timezone.utc)
        
    session.commit()
    logger.info(f"Generated {len(held_emails)} hold reminders.")

@celery_app.task
def run_weekly_product_monitor():
    """
    Weekly monitor of all enabled assets.
    """
    import asyncio
    from backend.app.modules.intelligence.repository import list_assets

    from backend.app.modules.intelligence.service import run_extraction_for_asset

    logger.info("Running weekly product monitor")
    assets = [a for a in list_assets() if a.get("monitor_enabled")]

    async def _run_all() -> None:
        # Bounds how many *assets* get monitored at once. Actual browser
        # launches are separately capped process-wide by
        # extractor.RENDER_SEMAPHORE — this just stops every enabled asset
        # from starting its discovery/extraction pipeline in the same
        # instant, which is what the previous fire-and-forget
        # asyncio.ensure_future() loop did with no supervision or bound at
        # all (a failure in one asset's task was also silently lost, since
        # nothing ever awaited it).
        gate = asyncio.Semaphore(2)

        async def _run_one(asset: dict) -> None:
            async with gate:
                logger.info(f"Starting monitor for asset {asset.get('name') or asset['url']}")
                try:
                    await run_extraction_for_asset(asset["id"], kind="monitor")
                except Exception as exc:
                    logger.error(f"Error monitoring asset {asset['id']}: {exc}")

        await asyncio.gather(*(_run_one(asset) for asset in assets))

    asyncio.run(_run_all())
