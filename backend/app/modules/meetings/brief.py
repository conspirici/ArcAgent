"""
meeting_brief.py
Module 5 (FR-5.3/5.4/5.5) — BriefComposer + NotesScanner (SDD §3.3.1).

LLM provider is Groq, not Claude, matching Module 4's precedent
(docs/module4_dev_plan.md §2.1) and reusing module2_service's Groq client
construction / JSON-parsing convention rather than a second LLM SDK.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from backend.app.core.logging_utils import get_logger
from backend.app.modules.email.service import _groq_clients, _extract_json
from backend.app.modules.email.repository import check_and_increment_daily_llm_usage
from backend.app.core.llm_rate_limit import acquire_groq_slot

logger = get_logger("arcagent.module5.meeting_brief")

DEFAULT_MODULE5_THRESHOLDS = {
    "module5_notes_subject_pattern": "notes|recap|summary",
    "module5_notes_scan_window_hours": 24,
}

TALKING_POINTS_SYSTEM_PROMPT = """You are a sales/account-management assistant preparing an ops team member \
for an upcoming meeting. Output ONLY valid JSON with this exact key:
- "talking_points": a list of 3-5 short bullet strings covering context worth raising in the meeting, \
based on the recent email thread and the contact's current pipeline stage/step."""

NOTES_EXTRACTION_SYSTEM_PROMPT = """You are an operations assistant extracting follow-up action items from \
post-meeting notes. Output ONLY valid JSON with this exact key:
- "action_items": a list of short action-item strings mentioned in the notes below."""


def _load_module5_thresholds(db_session) -> dict[str, Any]:
    from backend.app.core.models import Threshold

    values = dict(DEFAULT_MODULE5_THRESHOLDS)
    try:
        rows = (
            db_session.query(Threshold)
            .filter(Threshold.key.in_(list(DEFAULT_MODULE5_THRESHOLDS.keys())))
            .all()
        )
        for row in rows:
            if row.key == "module5_notes_subject_pattern" and row.text_value:
                values[row.key] = row.text_value
            elif row.key == "module5_notes_scan_window_hours" and row.value is not None:
                values[row.key] = row.value
    except Exception as exc:
        logger.warning("meeting_brief: failed to load thresholds, using defaults: %s", exc)
    return values


def _generate_talking_points(entity, stage_or_step: str | None, db_session) -> list[str]:
    """FR-5.3. Fail-soft: returns [] on quota exhaustion or API failure — a
    brief missing talking points is still useful (stage/last-contact/action
    items remain real data)."""
    if not check_and_increment_daily_llm_usage(limit=1000):
        logger.warning("Groq daily quota full. Skipping talking-point generation for %s", entity.email)
        return []

    from backend.app.core.models import EmailMessage

    recent = (
        db_session.query(EmailMessage)
        .filter(EmailMessage.sender_email == entity.email)
        .order_by(EmailMessage.received_at.desc())
        .limit(5)
        .all()
    )
    thread_history = "\n\n".join(
        f"[{m.received_at}] {m.subject}: {(m.body_text or m.snippet or '')[:500]}"
        for m in reversed(recent)
    )
    label = entity.company_name or entity.contact_name or entity.email
    user_message = (
        f"Contact: {label}\nCurrent stage/step: {stage_or_step}\n\n"
        f"Recent email thread:\n{thread_history or '(no prior emails on file)'}"
    )

    for _, client in _groq_clients():
        for attempt in range(2):
            try:
                acquire_groq_slot()
                completion = client.chat.completions.create(
                    model="openai/gpt-oss-20b",
                    messages=[
                        {"role": "system", "content": TALKING_POINTS_SYSTEM_PROMPT},
                        {"role": "user", "content": user_message},
                    ],
                    temperature=0.2,
                    response_format={"type": "json_object"},
                    max_completion_tokens=500,
                )
                content = completion.choices[0].message.content or "{}"
                data = _extract_json(content)
                if data and isinstance(data.get("talking_points"), list):
                    return [str(p) for p in data["talking_points"]][:5]
            except Exception as exc:
                logger.warning("Groq talking-point generation attempt %d failed: %s", attempt, exc)
    return []


def compose_brief(entity_type: str, entity_id: int, event: dict, db_session) -> dict[str, Any] | None:
    """FR-5.3. Returns None only if the entity itself can't be loaded —
    every other piece (action items, talking points) fails soft to an empty
    value so a partial brief is still sent."""
    from backend.app.core.models import Lead, Client, EmailMessage, EmailActionItem

    if entity_type == "LEAD":
        entity = db_session.get(Lead, entity_id)
        stage_or_step = entity.pipeline_stage if entity else None
    elif entity_type == "CLIENT":
        entity = db_session.get(Client, entity_id)
        stage_or_step = entity.current_step if entity else None
    else:
        return None

    if not entity:
        return None

    last_message = (
        db_session.query(EmailMessage)
        .filter(EmailMessage.sender_email == entity.email)
        .order_by(EmailMessage.received_at.desc())
        .first()
    )
    last_contact_at = last_message.received_at if last_message else None

    try:
        action_items = (
            db_session.query(EmailActionItem)
            .join(EmailMessage, EmailActionItem.message_id == EmailMessage.id)
            .filter(EmailMessage.sender_email == entity.email, EmailActionItem.status == "OPEN")
            .all()
        )
        action_item_texts = [item.task for item in action_items]
    except Exception as exc:
        logger.warning("compose_brief: failed to load action items for %s %s: %s", entity_type, entity_id, exc)
        action_item_texts = []

    talking_points = _generate_talking_points(entity, stage_or_step, db_session)

    return {
        "entity_type": entity_type,
        "entity_id": entity_id,
        "entity_label": entity.company_name or entity.contact_name or entity.email,
        "stage_or_step": stage_or_step,
        "last_contact_at": last_contact_at,
        "action_items": action_item_texts,
        "talking_points": talking_points,
    }


def send_brief_email(account: dict, organizer_email: str, event: dict, brief: dict) -> bool:
    """FR-5.4 / Design decision #3: a real send (not a Gmail draft) to the
    account's own organizer address — never the lead/client's address."""
    try:
        import base64
        from email.message import EmailMessage as MimeMessage
        from backend.app.modules.email.service import _load_gmail_service

        service = _load_gmail_service(account["id"])

        subject = f"Meeting brief: {brief.get('entity_label') or 'Upcoming meeting'}"
        if event.get("summary"):
            subject += f" — {event['summary']}"

        lines = [
            f"Meeting: {event.get('summary') or '(no title)'}",
            f"When: {event.get('start')} — {event.get('end')}",
            "",
            f"Contact: {brief.get('entity_label')}",
            f"Stage/Step: {brief.get('stage_or_step') or 'Unknown'}",
            f"Last contact: {brief.get('last_contact_at') or 'No prior email on file'}",
            "",
            "Open action items:",
        ]
        action_items = brief.get("action_items") or []
        lines.extend(f"- {item}" for item in action_items) if action_items else lines.append("- None")
        lines.append("")
        lines.append("Talking points:")
        talking_points = brief.get("talking_points") or []
        lines.extend(f"- {point}" for point in talking_points) if talking_points else lines.append("- None generated")

        message = MimeMessage()
        message["To"] = organizer_email
        message["Subject"] = subject
        message.set_content("\n".join(lines))
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")

        service.users().messages().send(userId="me", body={"raw": raw}).execute()
        return True
    except Exception as exc:
        logger.error("Failed to send meeting brief email: %s", exc, exc_info=True)
        return False


def _extract_notes_action_items(message) -> list[str]:
    if not check_and_increment_daily_llm_usage(limit=1000):
        logger.warning("Groq daily quota full. Skipping notes extraction for message %s", message.id)
        return []

    text = (message.body_text or message.snippet or "")[:8000]
    if not text.strip():
        return []

    for _, client in _groq_clients():
        for attempt in range(2):
            try:
                acquire_groq_slot()
                completion = client.chat.completions.create(
                    model="openai/gpt-oss-20b",
                    messages=[
                        {"role": "system", "content": NOTES_EXTRACTION_SYSTEM_PROMPT},
                        {"role": "user", "content": text},
                    ],
                    temperature=0.1,
                    response_format={"type": "json_object"},
                    max_completion_tokens=500,
                )
                content = completion.choices[0].message.content or "{}"
                data = _extract_json(content)
                if data and isinstance(data.get("action_items"), list):
                    return [str(item) for item in data["action_items"]][:10]
            except Exception as exc:
                logger.warning("Groq notes extraction attempt %d failed: %s", attempt, exc)
    return []


def scan_for_notes(meeting, db_session) -> list[str]:
    """FR-5.5. Runs after meeting.ends_at has passed (checked by the caller).
    Design decision #4: matches inbound EmailMessage rows against a
    thresholds-config subject/sender pattern within a configurable window —
    no match, or extraction failure, is expected and returns [] rather than
    raising."""
    from backend.app.core.models import EmailMessage

    if not meeting.ends_at:
        return []

    thresholds = _load_module5_thresholds(db_session)
    pattern = thresholds["module5_notes_subject_pattern"]
    window_hours = thresholds["module5_notes_scan_window_hours"]

    ends_at = meeting.ends_at
    if ends_at.tzinfo is None:
        ends_at = ends_at.replace(tzinfo=timezone.utc)
    window_end = ends_at + timedelta(hours=window_hours)

    try:
        candidates = (
            db_session.query(EmailMessage)
            .filter(EmailMessage.received_at >= ends_at, EmailMessage.received_at <= window_end)
            .order_by(EmailMessage.received_at.asc())
            .all()
        )
    except Exception as exc:
        logger.warning("scan_for_notes: query failed for meeting %s: %s", meeting.id, exc)
        return []

    try:
        regex = re.compile(pattern, re.IGNORECASE)
    except re.error:
        logger.warning("scan_for_notes: invalid module5_notes_subject_pattern %r, skipping", pattern)
        return []

    match = next(
        (
            m for m in candidates
            if (m.subject and regex.search(m.subject)) or (m.sender_name and regex.search(m.sender_name))
        ),
        None,
    )
    if not match:
        return []

    return _extract_notes_action_items(match)
