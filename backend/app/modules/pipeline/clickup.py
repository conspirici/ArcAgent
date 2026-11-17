"""
clickup_service.py
Creates ClickUp tasks for Leads and Clients that trigger SRS-defined alert rules.
All rules are precisely aligned to FR-3.3, FR-3.4, FR-3.5, FR-3.6, FR-3.8, FR-3.11, FR-3.14.

Deduplication/audit: each rule that fires is reconciled against the `alerts`
table (SDD §4) — one open (unresolved) row per (entity_type, entity_id,
alert_type). A ClickUp task is only created when no open row already exists;
an open row is resolved once its underlying condition clears. The live
ClickUp open-task-name fetch is kept only as a secondary guard, in case an
Alert row was lost (e.g. a DB restore) while the ClickUp task still exists.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone, timedelta

import httpx

logger = logging.getLogger(__name__)

CLICKUP_API_BASE = "https://api.clickup.com/api/v2"

# Fallback values, used only if a key is missing from the `thresholds` table
# (e.g. a fresh DB before seeding). The `thresholds` table (SDD §4, §9) is the
# source of truth so overdue windows can be tuned without a code deploy.
DEFAULT_THRESHOLDS: dict[str, int] = {
    "lead_stall_days": 14,       # FR-3.3
    "new_referral_hours": 48,    # FR-3.4
    "proposal_sent_days": 5,     # FR-3.5
    "negotiation_days": 14,      # FR-3.6
    "step:Client Presentation": 7,
    "step:Pre-Client Onboarding": 14,
    "step:Reimbursement Strategy & Payment": 30,
    "step:Infrastructure Setup": 45,
    "step:Placement": 30,
    "step:Marketing & Social Media Outreach": 60,  # "ongoing" — use 60d safety net
    "step:Expansion": 60,
    "step:Finished/Paused": 0,   # suppressed per FR-3.14
    "dormant_client_days": 30,   # SDD §5 task #7
    "draft_audit_stale_hours": 48,  # SDD §5 task #8
}


def _load_thresholds(db_session) -> dict[str, int]:
    """Reads the `thresholds` config table, falling back to DEFAULT_THRESHOLDS
    for any key not present in the DB (FR-3.11 / SDD §4, §9)."""
    from backend.app.core.models import Threshold

    try:
        rows = db_session.query(Threshold).all()
        values = {row.key: row.value for row in rows}
    except Exception as exc:
        logger.warning("thresholds: failed to load from DB, using defaults: %s", exc)
        values = {}
    return {**DEFAULT_THRESHOLDS, **values}


def _days_since(dt: datetime | None) -> int:
    if not dt:
        return 0
    now = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (now - dt).days


def _hours_since(dt: datetime | None) -> float:
    if not dt:
        return 0
    now = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (now - dt).total_seconds() / 3600


def _headers(api_key: str) -> dict:
    return {"Authorization": api_key, "Content-Type": "application/json"}


def _fetch_open_tasks(list_id: str, api_key: str) -> set[str]:
    """Returns a set of existing open task names to prevent duplicates."""
    try:
        resp = httpx.get(
            f"{CLICKUP_API_BASE}/list/{list_id}/task",
            headers=_headers(api_key),
            params={"statuses[]": ["open", "in progress", "to do"], "page": 0},
            timeout=15,
        )
        resp.raise_for_status()
        return {t["name"] for t in resp.json().get("tasks", [])}
    except Exception as exc:
        logger.error("ClickUp: failed to fetch open tasks: %s", exc)
        return set()


def _create_task(
    list_id: str,
    api_key: str,
    name: str,
    description: str,
    priority: int = 2,  # 1=urgent, 2=high, 3=normal, 4=low
) -> str | None:
    """Creates a single ClickUp task. Returns the created task's ClickUp ID, or None on failure."""
    try:
        resp = httpx.post(
            f"{CLICKUP_API_BASE}/list/{list_id}/task",
            headers=_headers(api_key),
            json={"name": name, "description": description, "priority": priority},
            timeout=15,
        )
        resp.raise_for_status()
        task_id = resp.json().get("id")
        logger.info("ClickUp: created task '%s' (id=%s)", name, task_id)
        return task_id
    except Exception as exc:
        logger.error("ClickUp: failed to create task '%s': %s", name, exc)
        return None


def _resolve_open_alert(db_session, entity_type: str, entity_id: int, alert_type: str) -> int:
    """Marks an open alert of this type resolved (its underlying condition cleared).
    Returns 1 if a row was resolved, 0 if none was open."""
    from backend.app.core.models import Alert

    open_alert = (
        db_session.query(Alert)
        .filter(
            Alert.entity_type == entity_type,
            Alert.entity_id == entity_id,
            Alert.alert_type == alert_type,
            Alert.resolved_at.is_(None),
        )
        .first()
    )
    if not open_alert:
        return 0
    open_alert.resolved_at = datetime.now(timezone.utc)
    db_session.commit()
    return 1


def _sync_alert(
    db_session, existing_task_names: set[str],
    *, entity_type: str, entity_id: int, alert_type: str, condition_met: bool,
    list_id: str, api_key: str,
    name: str | None = None, description: str | None = None, priority: int = 2,
) -> tuple[int, int]:
    """
    Reconciles one alert rule for one entity against the `alerts` table
    (FR-3.16 dedup + SDD §4 audit trail). Returns (created, resolved), each 0 or 1:
      - condition cleared + an open alert exists -> resolve it
      - condition true + no open alert -> create the ClickUp task, record the alert
      - condition true + an open alert already exists -> no-op, already raised
    """
    from backend.app.core.models import Alert

    if not condition_met:
        return (0, _resolve_open_alert(db_session, entity_type, entity_id, alert_type))

    already_open = (
        db_session.query(Alert)
        .filter(
            Alert.entity_type == entity_type,
            Alert.entity_id == entity_id,
            Alert.alert_type == alert_type,
            Alert.resolved_at.is_(None),
        )
        .first()
    )
    if already_open:
        return (0, 0)

    if name in existing_task_names:
        # A matching ClickUp task already exists (e.g. this Alert row was lost) —
        # record the audit row without creating a duplicate task.
        db_session.add(Alert(entity_type=entity_type, entity_id=entity_id, alert_type=alert_type))
        db_session.commit()
        return (0, 0)

    clickup_task_id = _create_task(list_id, api_key, name, description, priority)
    if not clickup_task_id:
        return (0, 0)

    db_session.add(Alert(
        entity_type=entity_type, entity_id=entity_id, alert_type=alert_type,
        clickup_task_id=clickup_task_id,
    ))
    db_session.commit()
    return (1, 0)


def advance_stage_from_activity(db_session=None) -> dict:
    """
    SDD §5 task #4 / docs/gap_closure_plan.md Design decision #1: advances a
    lead out of New Referral once a reply signal arrives — the one stage
    transition the SRS defines a machine-checkable rule for (FR-3.4's "no
    action taken" window implies the converse: action taken should move the
    lead on). `Lead.last_activity_at` is already reset by
    `module2_store.match_crm_entity` whenever an inbound email matches an
    existing lead, so a fresh reply is `last_activity_at > date_entered_status`.

    Every other stage transition stays human-driven via
    PATCH /api/setup/contacts/{id}/stage — no FR defines a rule for them.
    """
    from backend.app.core.models import Lead

    close_session = db_session is None
    if close_session:
        from backend.app.core.database import get_session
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


def sync_overdue_tasks(db_session=None) -> dict:
    """
    Main entry point called by the Celery daily orchestration task.
    Applies all SRS alert rules against the Leads and Clients tables
    and creates precisely named ClickUp tasks per each rule.
    """
    from backend.app.core.settings import settings

    api_key = getattr(settings, "clickup_api_key", None)
    list_id = getattr(settings, "clickup_list_id", None)

    if not api_key or not list_id:
        logger.warning("CLICKUP_API_KEY or CLICKUP_LIST_ID not set — skipping ClickUp sync.")
        return {"skipped": True, "reason": "ClickUp credentials not configured"}

    close_session = db_session is None
    if close_session:
        from backend.app.core.database import get_session
        db_session = next(get_session())

    try:
        from backend.app.core.models import Lead, Client

        thresholds = _load_thresholds(db_session)
        existing = _fetch_open_tasks(list_id, api_key)
        created = 0
        skipped = 0
        resolved = 0

        now = datetime.now(timezone.utc)

        # ─── LEAD RULES ────────────────────────────────────────────────────────

        leads = db_session.query(Lead).all()
        for lead in leads:
            label = lead.company_name or lead.contact_name or lead.email

            # A lead occupies exactly one of these rule buckets at a time (mutually
            # exclusive via the `continue`s below) — resolve any bucket that no
            # longer applies now that the lead has moved stage.
            active_stage_alert = {
                "New Referral": "new_referral_stalled",
                "Proposal Sent": "proposal_unanswered",
                "Negotiation": "negotiation_stalled",
            }.get(lead.pipeline_stage, "lead_stalled")
            for other_type in ("new_referral_stalled", "proposal_unanswered", "negotiation_stalled", "lead_stalled"):
                if other_type != active_stage_alert:
                    resolved += _resolve_open_alert(db_session, "LEAD", lead.id, other_type)
            if lead.pipeline_stage != "Closed-Lost":
                resolved += _resolve_open_alert(db_session, "LEAD", lead.id, "reactivation_due")

            # FR-3.4: New Referral — no action within N hours (config: new_referral_hours)
            if lead.pipeline_stage == "New Referral":
                hours = _hours_since(lead.date_entered_status)
                condition_met = hours >= thresholds["new_referral_hours"]
                name = f"[URGENT] New Referral: {label}"
                desc = (
                    f"Lead '{label}' (L-{lead.id}) was added to 'New Referral' "
                    f"{int(hours)} hours ago with no follow-up action taken.\n\n"
                    f"Email: {lead.email}\nOwner: {lead.owner or 'Unassigned'}\n\n"
                    f"Action: Contact this lead immediately."
                )
                c, r = _sync_alert(
                    db_session, existing, entity_type="LEAD", entity_id=lead.id,
                    alert_type="new_referral_stalled", condition_met=condition_met,
                    list_id=list_id, api_key=api_key, name=name, description=desc, priority=1,
                )
                created += c
                resolved += r
                if not condition_met:
                    skipped += 1
                continue

            # FR-3.5: Proposal Sent — no reply within N days (config: proposal_sent_days)
            if lead.pipeline_stage == "Proposal Sent":
                days = _days_since(lead.date_entered_status)
                condition_met = days >= thresholds["proposal_sent_days"]
                name = f"[FOLLOW-UP] {label} — Proposal unanswered"
                desc = (
                    f"Lead '{label}' (L-{lead.id}) has been in 'Proposal Sent' for {days} days "
                    f"with no recorded reply.\n\n"
                    f"Email: {lead.email}\nOwner: {lead.owner or 'Unassigned'}\n\n"
                    f"Action: Send a follow-up. A draft has been queued in the Email Triage dashboard."
                )
                c, r = _sync_alert(
                    db_session, existing, entity_type="LEAD", entity_id=lead.id,
                    alert_type="proposal_unanswered", condition_met=condition_met,
                    list_id=list_id, api_key=api_key, name=name, description=desc, priority=1,
                )
                created += c
                resolved += r
                if condition_met:
                    # Also queue a follow-up draft in Module 2
                    _queue_follow_up_draft(lead, db_session)
                else:
                    skipped += 1
                continue

            # FR-3.6: Negotiation — stalled for N+ days (config: negotiation_days)
            if lead.pipeline_stage == "Negotiation":
                days = _days_since(lead.date_entered_status)
                condition_met = days >= thresholds["negotiation_days"]
                name = f"[NEGOTIATION STALLED] {label}"
                desc = (
                    f"Lead '{label}' (L-{lead.id}) has been in 'Negotiation' for {days} days.\n\n"
                    f"Email: {lead.email}\nOwner: {lead.owner or 'Unassigned'}\n\n"
                    f"Action: Re-engage or close this deal."
                )
                c, r = _sync_alert(
                    db_session, existing, entity_type="LEAD", entity_id=lead.id,
                    alert_type="negotiation_stalled", condition_met=condition_met,
                    list_id=list_id, api_key=api_key, name=name, description=desc, priority=2,
                )
                created += c
                resolved += r
                if not condition_met:
                    skipped += 1
                continue

            # FR-3.3: General STALLED — N+ days in same stage AND no recent email activity
            days_in_stage = _days_since(lead.date_entered_status)
            days_since_activity = _days_since(lead.last_activity_at)
            lead_stall_days = thresholds["lead_stall_days"]
            truly_stalled = days_in_stage >= lead_stall_days and (
                lead.last_activity_at is None or days_since_activity >= lead_stall_days
            )
            name = f"[STALLED] Lead: {label}"
            desc = (
                f"Lead '{label}' (L-{lead.id}) has been in stage '{lead.pipeline_stage}' "
                f"for {days_in_stage} days with no email activity recorded.\n\n"
                f"Email: {lead.email}\nOwner: {lead.owner or 'Unassigned'}\n\n"
                f"Action: Log an activity or advance this lead."
            )
            priority = 1 if days_in_stage > 30 else 2
            c, r = _sync_alert(
                db_session, existing, entity_type="LEAD", entity_id=lead.id,
                alert_type="lead_stalled", condition_met=truly_stalled,
                list_id=list_id, api_key=api_key, name=name, description=desc, priority=priority,
            )
            created += c
            resolved += r
            if not truly_stalled:
                skipped += 1

            # FR-3.8: 90-day reactivation reminder for Closed-Lost
            if lead.pipeline_stage == "Closed-Lost" and lead.reactivation_due:
                reactivation_due = lead.reactivation_due
                if reactivation_due.tzinfo is None:
                    reactivation_due = reactivation_due.replace(tzinfo=timezone.utc)
                condition_met = now >= reactivation_due
                name = f"[REACTIVATION] {label} — 90-day window reached"
                desc = (
                    f"Lead '{label}' (L-{lead.id}) was marked Closed-Lost 90 days ago.\n"
                    f"Loss Reason: {lead.loss_reason or 'Not recorded'}\n\n"
                    f"Email: {lead.email}\n\n"
                    f"Action: Assess if this lead is ready to re-enter the pipeline."
                )
                c, r = _sync_alert(
                    db_session, existing, entity_type="LEAD", entity_id=lead.id,
                    alert_type="reactivation_due", condition_met=condition_met,
                    list_id=list_id, api_key=api_key, name=name, description=desc, priority=3,
                )
                created += c
                resolved += r

        # ─── CLIENT RULES ──────────────────────────────────────────────────────

        from backend.app.modules.pipeline.tier_scoring import is_highest_priority

        # FR-3.14: Paused clients are suppressed from standard overdue checks
        active_clients = db_session.query(Client).filter(Client.status != "Paused").all()
        for client in active_clients:
            # A client can't be both Active and Paused, so a check-in alert from a
            # prior pause no longer applies once the client is active again.
            resolved += _resolve_open_alert(db_session, "CLIENT", client.id, "pause_checkin_due")

            label = client.company_name or client.contact_name or client.email
            threshold = thresholds.get(f"step:{client.current_step}", 0)
            if threshold == 0:
                resolved += _resolve_open_alert(db_session, "CLIENT", client.id, "step_overdue")
                skipped += 1
                continue

            days = _days_since(client.date_entered_status)
            condition_met = days >= threshold
            name = f"[OVERDUE] Client: {label} — {client.current_step}"
            desc = (
                f"Client '{label}' (C-{client.id}) has been in step "
                f"'{client.current_step}' for {days} days "
                f"(threshold: {threshold} days).\n\n"
                f"Email: {client.email}\nTier: {client.tier or 'Not set'}\n\n"
                f"Action: Review and advance this client's step."
            )
            # FR-O.4: Tier 4 / Expansion clients are always flagged highest priority.
            priority = 1 if (is_highest_priority(client) or days > threshold * 2) else 2
            c, r = _sync_alert(
                db_session, existing, entity_type="CLIENT", entity_id=client.id,
                alert_type="step_overdue", condition_met=condition_met,
                list_id=list_id, api_key=api_key, name=name, description=desc, priority=priority,
            )
            created += c
            resolved += r
            if not condition_met:
                skipped += 1

        # FR-3.14: 60-day paused check-in reminders
        paused_clients = db_session.query(Client).filter(Client.status == "Paused").all()
        for client in paused_clients:
            # Mirror image of the above — a step-overdue alert from before the
            # pause no longer applies while the client is paused.
            resolved += _resolve_open_alert(db_session, "CLIENT", client.id, "step_overdue")

            if not client.checkin_due:
                continue
            checkin_due = client.checkin_due
            if checkin_due.tzinfo is None:
                checkin_due = checkin_due.replace(tzinfo=timezone.utc)
            condition_met = now >= checkin_due
            label = client.company_name or client.contact_name or client.email
            name = f"[CHECK-IN DUE] Client: {label} — 60-day pause review"
            desc = (
                f"Client '{label}' (C-{client.id}) has been Paused for 60 days.\n"
                f"Pause Reason: {client.pause_reason or 'Not recorded'}\n\n"
                f"Email: {client.email}\n\n"
                f"Action: Decide whether to reactivate or formally close this client."
            )
            c, r = _sync_alert(
                db_session, existing, entity_type="CLIENT", entity_id=client.id,
                alert_type="pause_checkin_due", condition_met=condition_met,
                list_id=list_id, api_key=api_key, name=name, description=desc, priority=2,
            )
            created += c
            resolved += r

        logger.info(
            "ClickUp sync: %d tasks created, %d skipped, %d alerts resolved.",
            created, skipped, resolved,
        )
        return {"skipped": False, "tasks_created": created, "tasks_skipped": skipped, "alerts_resolved": resolved}

    except Exception as exc:
        logger.error("ClickUp sync failed: %s", exc, exc_info=True)
        return {"skipped": False, "error": str(exc)}
    finally:
        if close_session:
            db_session.close()


def check_dormant_clients(db_session=None) -> dict:
    """
    SDD §5 task #7 / docs/orchestration_completion_plan.md Design decision #4:
    flags active (non-Paused) clients with no inbound email activity in
    `dormant_client_days` as dormant. This is Module 3's "no activity at all"
    gap — the Lead pipeline already has a robust per-stage stall check
    (FR-3.3, `sync_overdue_tasks` above); Clients have no equivalent, since
    the existing client check is time-*in-step*, not last-*contact*.

    Writes/resolves an `Alert` row even when ClickUp isn't configured (the
    digest's alert-table read must work without ClickUp), only skipping the
    ClickUp task-creation half in that case — same guard `sync_overdue_tasks`
    uses for "not configured".
    """
    from backend.app.core.settings import settings
    from backend.app.core.models import Client, EmailMessage, Alert
    from backend.app.modules.pipeline.tier_scoring import is_highest_priority

    api_key = getattr(settings, "clickup_api_key", None)
    list_id = getattr(settings, "clickup_list_id", None)
    clickup_configured = bool(api_key and list_id)
    if not clickup_configured:
        logger.warning("CLICKUP_API_KEY or CLICKUP_LIST_ID not set — dormant check will only write Alert rows, no ClickUp tasks.")

    close_session = db_session is None
    if close_session:
        from backend.app.core.database import get_session
        db_session = next(get_session())

    try:
        thresholds = _load_thresholds(db_session)
        dormant_days = thresholds["dormant_client_days"]
        existing = _fetch_open_tasks(list_id, api_key) if clickup_configured else set()

        flagged = 0
        resolved = 0
        skipped = 0

        clients = db_session.query(Client).filter(Client.status != "Paused").all()
        for client in clients:
            last_contact = (
                db_session.query(EmailMessage)
                .filter(EmailMessage.sender_email == client.email)
                .order_by(EmailMessage.received_at.desc())
                .first()
            )
            anchor = last_contact.received_at if last_contact else client.date_entered_status
            condition_met = anchor is None or _days_since(anchor) >= dormant_days

            if not condition_met:
                resolved += _resolve_open_alert(db_session, "CLIENT", client.id, "client_dormant")
                skipped += 1
                continue

            label = client.company_name or client.contact_name or client.email
            name = f"[DORMANT] Client: {label}"
            contact_note = f"last contact: {anchor.isoformat()}" if anchor else "no contact on file"
            desc = (
                f"Client '{label}' (C-{client.id}) has had no inbound email activity in "
                f"{dormant_days}+ days ({contact_note}).\n\n"
                f"Email: {client.email}\nTier: {client.tier or 'Not set'}\n\n"
                f"Action: Reach out to confirm the client is still engaged."
            )
            priority = 1 if is_highest_priority(client) else 2

            if clickup_configured:
                c, r = _sync_alert(
                    db_session, existing, entity_type="CLIENT", entity_id=client.id,
                    alert_type="client_dormant", condition_met=True,
                    list_id=list_id, api_key=api_key, name=name, description=desc, priority=priority,
                )
                flagged += c
                resolved += r
            else:
                already_open = (
                    db_session.query(Alert)
                    .filter(
                        Alert.entity_type == "CLIENT", Alert.entity_id == client.id,
                        Alert.alert_type == "client_dormant", Alert.resolved_at.is_(None),
                    )
                    .first()
                )
                if not already_open:
                    db_session.add(Alert(entity_type="CLIENT", entity_id=client.id, alert_type="client_dormant"))
                    db_session.commit()
                    flagged += 1

        logger.info(
            "Dormant check: %d clients flagged, %d resolved, %d not dormant.",
            flagged, resolved, skipped,
        )
        return {
            "clients_flagged": flagged, "alerts_resolved": resolved, "clients_not_dormant": skipped,
            "clickup_configured": clickup_configured,
        }
    except Exception as exc:
        logger.error("Dormant check failed: %s", exc, exc_info=True)
        return {"error": str(exc)}
    finally:
        if close_session:
            db_session.close()


def _queue_follow_up_draft(lead, db_session) -> None:
    """
    FR-3.5: Queues a follow-up email draft into Module 2's draft pipeline
    so it appears in the Email Triage dashboard for human approval.

    EmailDraft models a reply to an existing inbound EmailMessage (message_id is
    NOT NULL there), so we anchor the draft to a synthetic EmailMessage tagged
    category="MODULE3_FOLLOWUP" — that tag is also how we detect an
    already-queued follow-up for this lead, so we don't create a duplicate.
    """
    try:
        import hashlib
        from backend.app.core.models import EmailAccount, EmailMessage, EmailDraft

        account = (
            db_session.query(EmailAccount)
            .filter(EmailAccount.active == True)
            .order_by(EmailAccount.id)
            .first()
        )
        if not account:
            logger.warning("FR-3.5: No active EmailAccount configured — cannot queue follow-up draft.")
            return

        existing = (
            db_session.query(EmailDraft)
            .join(EmailMessage, EmailDraft.message_id == EmailMessage.id)
            .filter(
                EmailMessage.category == "MODULE3_FOLLOWUP",
                EmailMessage.sender_email == lead.email,
                EmailDraft.status == "PENDING",
            )
            .first()
        )
        if existing:
            return

        label = lead.company_name or lead.contact_name or lead.email
        subject = f"Following up on our proposal — {label}"
        body = (
            f"Hi {lead.contact_name or 'there'},\n\n"
            f"I wanted to follow up on the proposal I sent a few days ago. "
            f"Please let me know if you have any questions or if you'd like to discuss next steps.\n\n"
            f"Looking forward to hearing from you.\n\n"
            f"Best regards"
        )

        provider_message_id = f"module3-followup-{lead.id}-{int(datetime.now(timezone.utc).timestamp())}"
        message = EmailMessage(
            account_id=account.id,
            provider_message_id=provider_message_id,
            sender_email=lead.email,
            sender_name=lead.contact_name,
            subject=f"[Module 3 auto-followup] {subject}",
            category="MODULE3_FOLLOWUP",
            status="PROCESSED",
            reply_needed=True,
            message_hash=hashlib.sha256(provider_message_id.encode("utf-8")).hexdigest(),
            raw_json={"source": "module3_auto", "lead_id": lead.id},
        )
        db_session.add(message)
        db_session.flush()  # assign message.id for the draft's FK

        draft = EmailDraft(
            message_id=message.id,
            subject=subject,
            body_text=body,
            status="PENDING",
        )
        db_session.add(draft)
        db_session.commit()
        logger.info("FR-3.5: Queued follow-up draft for lead %s", lead.email)
    except Exception as exc:
        db_session.rollback()
        logger.warning("FR-3.5: Failed to queue follow-up draft: %s", exc)
