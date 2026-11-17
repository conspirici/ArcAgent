"""
lead_intake.py
Module 4 — New Lead Classification (FR-4.1-4.6, SDD §3.2).

Called from Module 2's ingestion path (module2_service.import_email_batch)
when ContactMatcher (module2_store.match_crm_entity) finds no existing
Lead/Client for an inbound sender. Creates the Lead row directly from the
triggering email's thread context, extracts company/product/market/intent
and a Warm/Cold/Referral classification + briefing card via lead_extractor
(FR-4.1/4.3/4.5), scores it with the shared TierScorer, and raises the
FR-4.6 fast-path alert (notification + Alert audit row) for Tier 2+ initial
scores.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from backend.app.core.logging_utils import get_logger
from backend.app.modules.email.repository import get_session
from backend.app.core.models import Lead, EmailMessage, Alert
from backend.app.modules.pipeline.tier_scoring import score as score_tier, TierResult
from backend.app.modules.leads import extractor as lead_extractor

logger = get_logger("arcagent.module4")


_BRIEFING_NAME_LINE = re.compile(r'^\s*[-*]?\s*\**\s*Name\s*\**\s*:.*$', re.IGNORECASE | re.MULTILINE)


def _fix_briefing_card_name(card: str | None, contact_name: str | None) -> str | None:
    """Force the briefing card's Name line to match the resolved contact_name.

    The LLM writes the card in the same call that produces contact_name, and
    without this can independently pick a different (unverified, body-claimed)
    name for the card — producing a Lead where the Contact field and the
    Briefing disagree about who the sender is.
    """
    if not card or not contact_name:
        return card
    if _BRIEFING_NAME_LINE.search(card):
        return _BRIEFING_NAME_LINE.sub(lambda _m: f"- **Name:** {contact_name}", card, count=1)
    return card


def _is_reply_to_outreach(subject: str | None, raw_json: dict[str, Any] | None) -> bool:
    """FR-4.3/4.4: reply to prior outreach vs. an unsolicited inbound inquiry."""
    if subject and subject.strip().lower().startswith("re:"):
        return True
    payload = (raw_json or {}).get("payload")
    if isinstance(payload, dict):
        for header in payload.get("headers") or []:
            name = str(header.get("name") or "").lower()
            if name in ("in-reply-to", "references") and header.get("value"):
                return True
    return False


def maybe_create_lead_from_email(record, db_session=None, own_display_name: str | None = None) -> dict[str, Any] | None:
    """
    FR-4.1-4.6: run after Module 2's ContactMatcher misses on an inbound
    sender. Creates a minimal Lead row from the triggering email. Returns a
    summary dict, or None if no lead was created (no sender email, or a Lead
    for this address already exists).

    own_display_name identifies the connected mailbox's own owner, so the
    body-derived contact_name extraction (see lead_extractor) never mistakes
    a stray mention of your own name in the email for the lead's identity.
    """
    if not record.sender_email:
        return None

    close_session = db_session is None
    session = db_session or get_session()
    try:
        existing = session.query(Lead).filter(Lead.email == record.sender_email).first()
        if existing:
            return None

        now = datetime.now(timezone.utc)
        is_reply = _is_reply_to_outreach(record.subject, record.raw_json)
        stage = "Contacted" if is_reply else "New Referral"

        thirty_days_ago = now - timedelta(days=30)
        contacts_last_30d = (
            session.query(EmailMessage)
            .filter(
                EmailMessage.sender_email == record.sender_email,
                EmailMessage.received_at >= thirty_days_ago,
            )
            .count()
        )

        result = score_tier(entered_at=now, completed_steps=None, contacts_last_30d=contacts_last_30d, now=now)

        # FR-4.1/4.3/4.5: extraction is fail-soft — on failure (quota, API error,
        # malformed response) fall back to Warm/Cold from the reply heuristic
        # alone; Referral is never guessed without LLM evidence.
        extraction = lead_extractor.extract(record, is_reply=is_reply, own_display_name=own_display_name)
        if extraction:
            product_type = extraction["product_type"]
            market = extraction["market"]
            message_intent = extraction["message_intent"]
            briefing_card = extraction["briefing_card"]
            lead_classification = extraction["classification"]
        else:
            product_type = None
            market = None
            message_intent = None
            briefing_card = None
            lead_classification = "Warm" if is_reply else "Cold"

        company_name = (extraction and extraction.get("company")) or record.sender_name
        # The Gmail account's own display name (record.sender_name, from the
        # verified From header) is the source of truth for who this is.
        # extraction["contact_name"] is parsed from the email BODY, which the
        # sender fully controls and can put anything in (e.g. "my name is
        # John") — it's only a fallback for when the header itself has no
        # usable name (a bare address with no display name set).
        contact_name = record.sender_name or (extraction and extraction.get("contact_name"))
        briefing_card = _fix_briefing_card_name(briefing_card, contact_name)

        lead = Lead(
            company_name=company_name,
            contact_name=contact_name,
            email=record.sender_email,
            pipeline_stage=stage,
            source="module2_auto",
            date_entered_status=now,
            last_activity_at=now,
            product_type=product_type,
            market=market,
            message_intent=message_intent,
            lead_classification=lead_classification,
            briefing_card=briefing_card,
            tier=result.tier,
            tier_score=result.score,
        )
        session.add(lead)
        session.commit()
        session.refresh(lead)

        logger.info(
            "FR-4.5: created lead L-%s (%s) at stage '%s', classification '%s', score %d/12 (tier %d)",
            lead.id, lead.email, stage, lead_classification, result.score, result.tier,
        )

        if result.tier >= 2:
            _raise_new_lead_alert(session, lead, result)

        return {"lead_id": lead.id, "stage": stage, "tier": result.tier, "score": result.score}
    except Exception as exc:
        session.rollback()
        logger.warning("Module 4: failed to create lead for %s: %s", record.sender_email, exc)
        return None
    finally:
        if close_session:
            session.close()


def _raise_new_lead_alert(session, lead: Lead, result: TierResult) -> None:
    """FR-4.6: alert the ops lead immediately for a Tier 2+ new lead, bypassing the
    daily digest — and record it in the Alert audit trail (SDD §4), matching the
    pattern clickup_service.py already uses for Module 3 alerts."""
    try:
        session.add(Alert(entity_type="LEAD", entity_id=lead.id, alert_type="NEW_LEAD_TIER2"))
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.warning("FR-4.6: failed to record Alert row for lead %s: %s", lead.email, exc)

    try:
        from backend.app.modules.notifications.service import create_notification

        label = lead.company_name or lead.email
        create_notification(
            title=f"New Tier {result.tier} lead: {label}",
            message=f"{label} ({lead.email}) scored {result.score}/12 (Tier {result.tier}) on first contact.",
            type="LEAD_HIGH_TIER",
            action_url=f"/pipeline?lead={lead.id}",
        )
    except Exception as exc:
        logger.warning("FR-4.6: failed to raise new-lead alert for %s: %s", lead.email, exc)
