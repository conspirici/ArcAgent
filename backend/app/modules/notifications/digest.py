"""
digest_service.py
FR-3.7 / SDD §5 task #12 (docs/orchestration_completion_plan.md Phase 5):
composes and sends the daily ops digest (to SUPER_ADMIN_EMAIL) and one team
digest per Lead-owner email address, reading primarily off the `alerts`
table so this doesn't become a parallel set of ad-hoc queries (Design
decision #8) — the one exception being new leads and e-commerce anomalies,
which have no Alert row today.

Plain text, sent via the same Gmail-send path Module 5 already built
(module2_service._load_gmail_service(...).users().messages().send()) — this
is an internal ops report, not a client-facing document (Design decision #7).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)


def _section(title: str, items: list[str]) -> list[str]:
    out = ["", title, "-" * 40]
    out.extend(items if items else ["(none)"])
    return out


def _open_alerts(db_session) -> list:
    """The 'full action list' (Design decision #8): every currently-open
    (unresolved) Alert row, oldest first."""
    from backend.app.core.models import Alert

    return (
        db_session.query(Alert)
        .filter(Alert.resolved_at.is_(None))
        .order_by(Alert.raised_at)
        .all()
    )


def _label_alert(alert, db_session) -> dict:
    """Resolves an Alert row to a human line + FR-O.4 urgency flag."""
    from backend.app.core.models import Lead, Client, EmailDraft, EmailMessage
    from backend.app.modules.pipeline.tier_scoring import is_highest_priority

    label = f"{alert.entity_type} #{alert.entity_id} — {alert.alert_type}"
    is_urgent = False

    if alert.entity_type == "LEAD":
        lead = db_session.get(Lead, alert.entity_id)
        if lead:
            name = lead.company_name or lead.contact_name or lead.email
            label = f"Lead: {name} — {alert.alert_type} (owner: {lead.owner or 'Unassigned'})"
        is_urgent = alert.alert_type in {"new_referral_stalled"}
    elif alert.entity_type == "CLIENT":
        client = db_session.get(Client, alert.entity_id)
        if client:
            name = client.company_name or client.contact_name or client.email
            label = f"Client: {name} — {alert.alert_type} (tier {client.tier or 'unset'}, step {client.current_step})"
        is_urgent = is_highest_priority(client)
    elif alert.entity_type == "EMAIL_DRAFT":
        draft = db_session.get(EmailDraft, alert.entity_id)
        message = db_session.get(EmailMessage, draft.message_id) if draft else None
        subject = (message.subject if message else None) or "Untitled"
        to_address = (message.sender_email if message else None) or "unknown"
        label = f"Draft pending review: {subject} (to {to_address})"

    return {"label": label, "is_urgent": is_urgent}


_MAX_CHANGE_LINES_PER_STORE = 8


def _ecommerce_change_lines(db_session, *, since) -> list[str]:
    """Module 1's price/stock/listing changes since `since`, one header line
    per store ("Allbirds: 3 price changes, 1 out of stock") followed by the
    individual changes, capped per store."""
    from backend.app.modules.intelligence.repository import list_product_changes
    from backend.app.modules.intelligence.changes import summarize_counts

    by_store: dict[str, list[dict]] = {}
    for change in reversed(list_product_changes(since=since, limit=5000, session=db_session)):
        by_store.setdefault(change["asset_name"], []).append(change)
    lines = []
    for store, changes in by_store.items():
        lines.append(f"{store}: {summarize_counts(changes)}")
        for change in changes[:_MAX_CHANGE_LINES_PER_STORE]:
            lines.append(f"    {change['product_name'] or change['product_url']} — {change['summary']}")
        if len(changes) > _MAX_CHANGE_LINES_PER_STORE:
            lines.append(f"    …and {len(changes) - _MAX_CHANGE_LINES_PER_STORE} more (see Intelligence → Changes)")
    return lines


def compose_ops_digest(db_session, run) -> str:
    """FR-3.7's ops digest, sections in the order the SRS lists them, plus a
    Tier Changes section (Design decision #9 — tier_changed alerts are
    resolved at write time, so they'd never appear in the open-alerts list
    otherwise)."""
    from backend.app.core.models import Lead, Client, Alert

    now = datetime.now(timezone.utc)
    start_of_today = now.replace(hour=0, minute=0, second=0, microsecond=0)

    open_alerts = _open_alerts(db_session)
    labeled = [(alert, _label_alert(alert, db_session)) for alert in open_alerts]

    highest_priority_ids = {alert.id for alert, l in labeled if l["is_urgent"]}
    dormant_ids = {alert.id for alert, l in labeled if alert.alert_type == "client_dormant"}

    highest_priority = [l["label"] for alert, l in labeled if alert.id in highest_priority_ids]
    dormant = [l["label"] for alert, l in labeled if alert.id in dormant_ids]
    full_action_list = [
        l["label"] for alert, l in labeled
        if alert.id not in highest_priority_ids and alert.id not in dormant_ids
    ]

    new_leads = db_session.query(Lead).filter(Lead.created_at >= start_of_today).all()

    tier_change_alerts = (
        db_session.query(Alert)
        .filter(Alert.alert_type == "tier_changed", Alert.raised_at >= start_of_today)
        .all()
    )
    tier_changes = []
    for alert in tier_change_alerts:
        client = db_session.get(Client, alert.entity_id)
        if client:
            name = client.company_name or client.contact_name or client.email
            tier_changes.append(f"{name} — now Tier {client.tier}")

    ecommerce_changes = _ecommerce_change_lines(db_session, since=now - timedelta(hours=24))

    lines = [
        f"ArcAgent Daily Ops Digest — {now.strftime('%Y-%m-%d')}",
        "=" * 60,
    ]
    lines += _section("HIGHEST PRIORITY", highest_priority)
    lines += _section(
        "NEW LEADS TODAY",
        [lead.company_name or lead.contact_name or lead.email for lead in new_leads],
    )
    lines += _section("DORMANT CLIENTS", dormant)
    lines += _section("TIER CHANGES TODAY", tier_changes)
    lines += _section("FULL ACTION LIST", full_action_list)
    lines += _section("E-COMMERCE CHANGES (LAST 24H)", ecommerce_changes)
    lines += ["", "-" * 40, f"Run #{run.id} — started {run.started_at.isoformat()}"]
    return "\n".join(lines)


def compose_team_digest(owner_email: str, db_session) -> str:
    """Same layout, scoped to one Lead owner's own leads (Design decision
    #6) — skips the Dormant/E-commerce sections, which aren't lead-owner
    scoped."""
    from backend.app.core.models import Lead

    now = datetime.now(timezone.utc)
    start_of_today = now.replace(hour=0, minute=0, second=0, microsecond=0)

    leads = db_session.query(Lead).filter(Lead.owner == owner_email).all()
    lead_ids = {lead.id for lead in leads}

    open_alerts = [a for a in _open_alerts(db_session) if a.entity_type == "LEAD" and a.entity_id in lead_ids]
    labeled = [(alert, _label_alert(alert, db_session)) for alert in open_alerts]

    highest_priority = [l["label"] for alert, l in labeled if l["is_urgent"]]
    action_list = [l["label"] for alert, l in labeled if not l["is_urgent"]]
    new_leads_today = [lead for lead in leads if lead.created_at and lead.created_at >= start_of_today]

    lines = [
        f"ArcAgent Daily Team Digest for {owner_email} — {now.strftime('%Y-%m-%d')}",
        "=" * 60,
    ]
    lines += _section("HIGHEST PRIORITY", highest_priority)
    lines += _section(
        "NEW LEADS TODAY",
        [lead.company_name or lead.contact_name or lead.email for lead in new_leads_today],
    )
    lines += _section("YOUR ACTION LIST", action_list)
    return "\n".join(lines)


def send_digest_email(account, to_address: str, subject: str, body: str) -> bool:
    """Same raw-message-send pattern as meeting_brief.send_brief_email,
    duplicated locally rather than imported — that function's signature is
    meeting-specific, and four lines of boilerplate isn't worth a forced
    shared abstraction for two call sites (Design decision #7)."""
    try:
        import base64
        from email.message import EmailMessage as MimeMessage
        from backend.app.modules.email.service import _load_gmail_service

        service = _load_gmail_service(account.id)
        message = MimeMessage()
        message["To"] = to_address
        message["Subject"] = subject
        message.set_content(body)
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")

        service.users().messages().send(userId="me", body={"raw": raw}).execute()
        return True
    except Exception as exc:
        logger.error("Failed to send digest email to %s: %s", to_address, exc, exc_info=True)
        return False


def run_digest_delivery(run, db_session) -> dict:
    """SDD §5 task #12 entry point — called from run_daily_orchestration
    after the OrchestrationRun row exists (this is the one task that
    legitimately needs it)."""
    from backend.app.core.models import EmailAccount, Lead
    from backend.app.core.settings import settings

    account = (
        db_session.query(EmailAccount)
        .filter(EmailAccount.active == True)
        .order_by(EmailAccount.id)
        .first()
    )
    if not account:
        return {"skipped": True, "reason": "no active EmailAccount"}

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    ops_digest_sent = False
    if settings.super_admin_email:
        body = compose_ops_digest(db_session, run)
        ops_digest_sent = send_digest_email(
            account, settings.super_admin_email, f"ArcAgent Daily Ops Digest — {today}", body,
        )
    else:
        logger.warning("SUPER_ADMIN_EMAIL not set — skipping ops digest.")

    owners = db_session.query(Lead.owner).filter(Lead.owner.isnot(None)).distinct().all()
    team_digests_sent = 0
    skipped_no_email: list[str] = []
    for (owner,) in owners:
        if not owner:
            continue
        if "@" not in owner:
            skipped_no_email.append(owner)
            continue
        body = compose_team_digest(owner, db_session)
        if send_digest_email(account, owner, f"ArcAgent Daily Team Digest — {today}", body):
            team_digests_sent += 1

    return {
        "ops_digest_sent": ops_digest_sent,
        "team_digests_sent": team_digests_sent,
        "skipped_no_email": skipped_no_email,
    }
