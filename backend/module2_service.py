from __future__ import annotations

import base64
import hashlib
import sqlite3
import json
import math
import os
import re
import textwrap
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

from groq import Groq

from backend.logging_utils import get_logger
from backend.settings import settings
from backend.module2_store import (
    _now,
    create_email_triage_run,
    delete_crm_entity,
    get_crm_entity,
    get_email_account,
    get_email_draft,
    get_email_message,
    get_email_overview,
    list_crm_entities,
    list_email_accounts,
    list_email_action_items,
    list_email_drafts,
    list_email_messages,
    list_email_triage_runs,
    match_crm_entity,
    set_email_action_items,
    update_email_account,
    update_email_action_item,
    update_email_draft,
    update_email_triage_run,
    upsert_crm_entity,
    upsert_email_draft,
    upsert_email_message,
    is_email_processed,
    mark_email_processed,
    check_and_increment_daily_llm_usage,
)
from backend.db import count_usage, log_usage

logger = get_logger("arcagent.module2")

EMAIL_CATEGORIES = {"CLIENT", "LEAD", "DISTRIBUTOR", "VENDOR", "INTERNAL", "NOISE"}
TEXT_LIMIT = 12_000
EMAIL_STRICT_SCHEMA = {
    "category": "CLIENT|LEAD|DISTRIBUTOR|VENDOR|INTERNAL|NOISE",
    "subcategory": "string|null",
    "confidence": "number",
    "summary": "string",
    "reply_needed": "boolean",
    "reply_subject": "string|null",
    "reply_body": "string|null",
    "action_items": "list[object]",
    "notes": "string|null",
}

NOISE_HINTS = {
    "newsletter",
    "unsubscribe",
    "promotion",
    "marketing",
    "digest",
    "social",
    "notification",
    "no-reply",
    "noreply",
    "do not reply",
    "out of office",
}
VENDOR_HINTS = {
    "invoice",
    "receipt",
    "purchase order",
    "po ",
    "payment",
    "billing",
    "shipment",
    "shipping",
    "tracking",
    "renewal",
    "subscription",
    "remittance",
}
LEAD_HINTS = {
    "pricing",
    "quote",
    "proposal",
    "partnership",
    "demo",
    "introduction",
    "inquiry",
    "enquiry",
    "schedule a call",
    "consultation",
}
CLIENT_HINTS = {
    "please",
    "can you",
    "could you",
    "review",
    "approve",
    "update",
    "revision",
    "deliverable",
    "action item",
    "next step",
    "meeting",
    "timeline",
}
INTERNAL_DOMAINS = set(settings.module2_internal_domains)


@dataclass(slots=True)
class EmailRecord:
    account_id: int
    provider_message_id: str
    thread_id: str | None
    sender_email: str | None
    sender_name: str | None
    sender_domain: str | None
    subject: str | None
    snippet: str | None
    body_text: str | None
    body_html: str | None
    received_at: str | None
    raw_json: dict[str, Any]


def normalize_email_address(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip().lower()
    if "<" in value and ">" in value:
        match = re.search(r"<([^>]+)>", value)
        if match:
            value = match.group(1)
    return value or None


def sender_domain(value: str | None) -> str | None:
    email = normalize_email_address(value)
    if not email or "@" not in email:
        return None
    return email.split("@", 1)[1].strip().lower() or None


def _clean_text(value: str | None) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _clip(value: str | None, limit: int = TEXT_LIMIT) -> str:
    value = value or ""
    return value[:limit] if len(value) > limit else value


def _subject_text(record: EmailRecord) -> str:
    return _clean_text(record.subject)


def _body_text(record: EmailRecord) -> str:
    return _clean_text(record.body_text or record.snippet or "")


def _combined_text(record: EmailRecord) -> str:
    return _clip("\n\n".join(part for part in [_subject_text(record), _body_text(record)] if part))


def _bullet_action_items(text: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for line in text.splitlines():
        stripped = line.strip().lstrip("*-•")
        if not stripped:
            continue
        if line.lstrip().startswith(("- ", "* ", "• ", "1.", "2.", "3.", "4.", "5.")):
            items.append({"task": stripped.strip(), "priority": "medium", "due_hint": None})
    if items:
        return items[:6]
    ask_lines = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        lowered = sentence.lower()
        if any(hint in lowered for hint in ("please", "can you", "could you", "need", "review", "approve", "send", "confirm")):
            ask_lines.append(sentence.strip())
    return [{"task": item, "priority": "medium", "due_hint": None} for item in ask_lines[:4]]


def _build_fallback_draft(record: EmailRecord, summary: str) -> dict[str, Any]:
    name = record.sender_name or (record.sender_email or "there").split("@", 1)[0]
    subject = record.subject or "Follow-up"
    if not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"
    body = textwrap.dedent(
        f"""
        Hi {name},

        Thanks for the note. I reviewed your message and have captured the next steps below.

        {summary or 'We will take a look and get back to you shortly.'}

        Best,
        {settings.app_name}
        """
    ).strip()
    return {"reply_subject": subject, "reply_body": body, "reply_body_html": body.replace("\n", "<br>")}


def _normalize_category(value: Any) -> str:
    text = str(value or "NOISE").strip().upper()
    return text if text in EMAIL_CATEGORIES else "NOISE"


def _email_rule_score(record: EmailRecord, known_entity: dict[str, Any] | None = None) -> dict[str, Any]:
    text = _combined_text(record).lower()
    category = "NOISE"
    confidence = 0.45
    reply_needed = False
    matched_entity_id = known_entity.get("id") if known_entity else None
    matched_entity_kind = known_entity.get("kind") if known_entity else None

    if known_entity:
        category = _normalize_category(known_entity.get("kind") or "CLIENT")
        confidence = 0.96
        if category in {"CLIENT", "LEAD"}:
            reply_needed = any(hint in text for hint in CLIENT_HINTS) or "?" in text or len(text) > 300
        return {
            "category": category,
            "subcategory": None,
            "confidence": confidence,
            "summary": _subject_text(record) or _body_text(record)[:240],
            "reply_needed": reply_needed,
            "reply_subject": None,
            "reply_body": None,
            "reply_body_html": None,
            "action_items": _bullet_action_items(record.body_text or record.snippet or ""),
            "notes": f"Matched CRM entity {known_entity.get('name') or known_entity.get('email') or known_entity.get('domain')}",
            "matched_entity_id": matched_entity_id,
            "matched_entity_kind": matched_entity_kind,
        }

    if record.sender_domain and record.sender_domain in INTERNAL_DOMAINS:
        return {
            "category": "INTERNAL",
            "subcategory": None,
            "confidence": 0.98,
            "summary": _subject_text(record) or _body_text(record)[:240],
            "reply_needed": False,
            "reply_subject": None,
            "reply_body": None,
            "reply_body_html": None,
            "action_items": [],
            "notes": "Matched internal domain",
            "matched_entity_id": None,
            "matched_entity_kind": "INTERNAL",
        }

    if any(hint in text for hint in NOISE_HINTS):
        return {
            "category": "NOISE",
            "subcategory": "newsletter_or_notification",
            "confidence": 0.9,
            "summary": _subject_text(record) or _body_text(record)[:180],
            "reply_needed": False,
            "reply_subject": None,
            "reply_body": None,
            "reply_body_html": None,
            "action_items": [],
            "notes": "Noise heuristic matched",
            "matched_entity_id": None,
            "matched_entity_kind": None,
        }

    if any(hint in text for hint in VENDOR_HINTS):
        reply_needed = any(hint in text for hint in CLIENT_HINTS)
        return {
            "category": "VENDOR",
            "subcategory": None,
            "confidence": 0.84,
            "summary": _subject_text(record) or _body_text(record)[:180],
            "reply_needed": reply_needed,
            "reply_subject": None,
            "reply_body": None,
            "reply_body_html": None,
            "action_items": _bullet_action_items(record.body_text or record.snippet or ""),
            "notes": "Vendor heuristic matched",
            "matched_entity_id": None,
            "matched_entity_kind": None,
        }

    if any(hint in text for hint in LEAD_HINTS):
        return {
            "category": "LEAD",
            "subcategory": None,
            "confidence": 0.73,
            "summary": _subject_text(record) or _body_text(record)[:180],
            "reply_needed": True,
            "reply_subject": None,
            "reply_body": None,
            "reply_body_html": None,
            "action_items": _bullet_action_items(record.body_text or record.snippet or ""),
            "notes": "Lead heuristic matched",
            "matched_entity_id": None,
            "matched_entity_kind": None,
        }

    if any(hint in text for hint in CLIENT_HINTS):
        return {
            "category": "CLIENT",
            "subcategory": None,
            "confidence": 0.72,
            "summary": _subject_text(record) or _body_text(record)[:180],
            "reply_needed": True,
            "reply_subject": None,
            "reply_body": None,
            "reply_body_html": None,
            "action_items": _bullet_action_items(record.body_text or record.snippet or ""),
            "notes": "Client heuristic matched",
            "matched_entity_id": None,
            "matched_entity_kind": None,
        }

    return {
        "category": category,
        "subcategory": None,
        "confidence": confidence,
        "summary": _subject_text(record) or _body_text(record)[:180],
        "reply_needed": False,
        "reply_subject": None,
        "reply_body": None,
        "reply_body_html": None,
        "action_items": [],
        "notes": "Low-signal heuristic default",
        "matched_entity_id": None,
        "matched_entity_kind": None,
    }

def _groq_clients() -> list[tuple[str, Groq]]:
    keys = [settings.groq_api_key, settings.groq_api_key_2]
    clients: list[tuple[str, Groq]] = []
    for key in keys:
        if key:
            clients.append((key, Groq(api_key=key)))
    return clients


def _extract_json(raw_text: str) -> dict[str, Any] | None:
    text = re.sub(r"```json\s*", "", raw_text or "")
    text = re.sub(r"```\s*", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        return json.loads(text[start : end + 1])
    except Exception:
        return None


CLASSIFICATION_SYSTEM_PROMPT = """You are a strict email triage bot. Analyze the email below.
Output ONLY valid JSON with these exact keys:
- "reply_needed": boolean (true if the sender expects a human response or action)
- "category": "CLIENT" | "LEAD" | "VENDOR" | "INTERNAL" | "NOISE"
- "confidence": number (0.0 to 1.0)
- "summary": "one sentence summary"
- "action_items": [{"task": "string", "priority": "medium", "due_hint": "string"}]
- "questions_for_user": ["string"] (If you cannot answer the email without missing details from the user like specific dates or decisions, list the questions you need the user to answer. ONLY ask if absolutely necessary.)"""

DRAFTING_SYSTEM_PROMPT = """You are a professional operations assistant. Write a concise, warm, and helpful email reply.
Rules:
- Address the sender by name.
- Acknowledge any action items explicitly.
- Do NOT ask questions already answered in the email.
- Do not add fake promises. If you lack specific details (like a date, link, or decision), use a placeholder like [Insert Date] or [Insert Link] so the user can fill it in later.
- Keep it under 4 sentences unless complex."""

def _call_groq_classification(record: EmailRecord) -> dict[str, Any] | None:
    if not check_and_increment_daily_llm_usage(limit=1000):
        logger.warning(f"Groq daily quota full. Skipping classification for {record.provider_message_id}")
        return None

    user_message = f"Sender: {record.sender_email}\nSubject: {record.subject}\nEmail: {record.body_text or record.snippet}"
    for _, client in _groq_clients():
        for attempt in range(2):
            try:
                completion = client.chat.completions.create(
                    model="openai/gpt-oss-20b",
                    messages=[
                        {"role": "system", "content": CLASSIFICATION_SYSTEM_PROMPT},
                        {"role": "user", "content": user_message},
                    ],
                    temperature=0.1,
                    response_format={"type": "json_object"},
                    max_completion_tokens=1000
                )
                content = completion.choices[0].message.content or "{}"
                return json.loads(content)
            except Exception as exc:
                logger.warning(f"Groq classification attempt {attempt} failed: {exc}")
    return None

def _call_groq_drafting(record: EmailRecord, summary: str, user_instructions: str | None = None) -> str | None:
    if not check_and_increment_daily_llm_usage(limit=1000):
        logger.warning(f"Groq daily quota full. Skipping drafting for {record.provider_message_id}")
        return None

    user_message = f"Sender: {record.sender_name or record.sender_email}\nContext from triage: {summary}\nOriginal Email: {record.body_text or record.snippet}"
    if user_instructions:
        user_message += f"\nUser Instructions for Reply: {user_instructions}"
    user_message += "\nDraft:"
    for _, client in _groq_clients():
        for attempt in range(2):
            try:
                completion = client.chat.completions.create(
                    model="llama-3.3-70b-versatile",
                    messages=[
                        {"role": "system", "content": DRAFTING_SYSTEM_PROMPT},
                        {"role": "user", "content": user_message},
                    ],
                    temperature=0.3,
                    max_completion_tokens=1000
                )
                return completion.choices[0].message.content
            except Exception as exc:
                logger.warning(f"Groq drafting attempt {attempt} failed: {exc}")
    return None

def process_incoming_email(record: EmailRecord, known_entity: dict[str, Any] | None = None, user_instructions: str | None = None) -> dict[str, Any]:
    # 1. FAST PATH (No AI Tokens)
    if record.sender_domain and record.sender_domain in INTERNAL_DOMAINS:
        return {"category": "INTERNAL", "reply_needed": False, "summary": record.subject, "confidence": 1.0, "action_items": []}
    
    text = _combined_text(record).lower()
    if any(hint in text for hint in NOISE_HINTS) or "unsubscribe" in text:
        return {"category": "NOISE", "reply_needed": False, "summary": record.subject, "confidence": 0.9, "action_items": []}

    # 2. CLIENT FAST PATH TO DRAFTING
    if known_entity and known_entity.get("kind") in {"CLIENT", "LEAD"}:
        reply_needed = any(hint in text for hint in CLIENT_HINTS) or "?" in text or len(text) > 300
        summary = _subject_text(record) or _body_text(record)[:240]
        draft_body = None
        if reply_needed:
            draft_body = _call_groq_drafting(record, summary, user_instructions)
        return {
            "category": known_entity.get("kind"),
            "reply_needed": reply_needed,
            "summary": summary,
            "confidence": 0.96,
            "action_items": _bullet_action_items(record.body_text or record.snippet or ""),
            "ai_questions": [],
            "reply_body": draft_body,
            "reply_body_html": draft_body.replace("\n", "<br>") if draft_body else None,
            "matched_entity_id": known_entity.get("id"),
            "matched_entity_kind": known_entity.get("kind")
        }

    # 3. CLASSIFICATION STEP
    classification = _call_groq_classification(record)
    if not classification:
        # Error fallback
        return {"category": "NOISE", "status": "SKIPPED", "reply_needed": False, "summary": record.subject, "confidence": 0, "action_items": [], "ai_questions": []}

    reply_needed = bool(classification.get("reply_needed", False))
    confidence = float(classification.get("confidence", 0.5))
    summary = str(classification.get("summary") or record.subject)
    action_items = classification.get("action_items", [])
    if not isinstance(action_items, list):
        action_items = []
        
    questions_for_user = classification.get("questions_for_user", [])
    if not isinstance(questions_for_user, list):
        questions_for_user = []

    # 4. DECISION GATE & DRAFTING STEP
    draft_body = None
    if reply_needed and (confidence >= 0.7 or user_instructions):
        draft_body = _call_groq_drafting(record, summary, user_instructions)

    return {
        "category": _normalize_category(classification.get("category", "NOISE")),
        "reply_needed": reply_needed,
        "summary": summary,
        "confidence": confidence,
        "action_items": action_items,
        "ai_questions": questions_for_user,
        "reply_body": draft_body,
        "reply_body_html": draft_body.replace("\n", "<br>") if draft_body else None
    }


def _record_from_mapping(account_id: int, raw: dict[str, Any]) -> EmailRecord:
    payload = raw.copy()
    provider_message_id = str(payload.get("provider_message_id") or payload.get("message_id") or payload.get("id") or "").strip()
    if not provider_message_id:
        provider_message_id = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()
    received_at = payload.get("received_at")
    if isinstance(received_at, datetime):
        received_at = received_at.astimezone(timezone.utc).isoformat(timespec="seconds")
    raw_json = payload.get("raw_json") if isinstance(payload.get("raw_json"), dict) else payload
    return EmailRecord(
        account_id=account_id,
        provider_message_id=provider_message_id,
        thread_id=payload.get("thread_id"),
        sender_email=normalize_email_address(payload.get("sender_email")),
        sender_name=payload.get("sender_name"),
        sender_domain=payload.get("sender_domain") or sender_domain(payload.get("sender_email")),
        subject=payload.get("subject"),
        snippet=payload.get("snippet"),
        body_text=payload.get("body_text"),
        body_html=payload.get("body_html"),
        received_at=received_at,
        raw_json=raw_json,
    )


def _parse_gmail_headers(headers: list[dict[str, Any]]) -> dict[str, str]:
    data: dict[str, str] = {}
    for header in headers or []:
        name = str(header.get("name") or "").lower()
        value = str(header.get("value") or "")
        if name:
            data[name] = value
    return data


def _decode_gmail_body(data: str | None) -> str:
    if not data:
        return ""
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding).decode("utf-8", errors="replace")


def _extract_gmail_parts(payload: dict[str, Any]) -> tuple[str, str]:
    text_parts: list[str] = []
    html_parts: list[str] = []

    def walk(part: dict[str, Any]) -> None:
        mime = str(part.get("mimeType") or "").lower()
        body = part.get("body") or {}
        if body.get("data"):
            content = _decode_gmail_body(body.get("data"))
            if mime == "text/plain":
                text_parts.append(content)
            elif mime == "text/html":
                html_parts.append(content)
        for child in part.get("parts") or []:
            walk(child)

    walk(payload or {})
    return "\n".join(text_parts).strip(), "\n".join(html_parts).strip()


def gmail_message_to_record(account_id: int, message: dict[str, Any]) -> EmailRecord:
    payload = message.get("payload") or {}
    headers = _parse_gmail_headers(payload.get("headers") or [])
    body_text, body_html = _extract_gmail_parts(payload)
    subject = headers.get("subject")
    from_header = headers.get("from")
    sender_email = normalize_email_address(from_header)
    sender_name = None
    if from_header and "<" in from_header:
        sender_name = from_header.split("<", 1)[0].strip().strip('"') or None
    received_at = None
    if message.get("internalDate"):
        try:
            received_at = datetime.fromtimestamp(int(message["internalDate"]) / 1000, tz=timezone.utc).isoformat(timespec="seconds")
        except Exception:
            received_at = None
    elif headers.get("date"):
        try:
            received_at = parsedate_to_datetime(headers["date"]).astimezone(timezone.utc).isoformat(timespec="seconds")
        except Exception:
            received_at = None
    return EmailRecord(
        account_id=account_id,
        provider_message_id=str(message.get("id") or "").strip(),
        thread_id=message.get("threadId"),
        sender_email=sender_email,
        sender_name=sender_name,
        sender_domain=sender_domain(sender_email),
        subject=subject,
        snippet=message.get("snippet"),
        body_text=body_text or None,
        body_html=body_html or None,
        received_at=received_at,
        raw_json=message,
    )


def _store_triaged_record(record: EmailRecord, triage: dict[str, Any]) -> dict[str, Any]:
    account = get_email_account(record.account_id)
    if account and not account.get("active", True):
        raise RuntimeError("Email account is disabled")
    message = upsert_email_message(
        record.account_id,
        {
            "provider_message_id": record.provider_message_id,
            "thread_id": record.thread_id,
            "sender_email": record.sender_email,
            "sender_name": record.sender_name,
            "sender_domain": record.sender_domain,
            "subject": record.subject,
            "snippet": record.snippet,
            "body_text": record.body_text,
            "body_html": record.body_html,
            "received_at": record.received_at,
            "raw_json": record.raw_json,
            "category": triage["category"],
            "subcategory": triage.get("subcategory"),
            "confidence": triage.get("confidence"),
            "matched_entity_id": triage.get("matched_entity_id"),
            "reply_needed": triage.get("reply_needed"),
            "status": "TRIAGED" if triage["category"] != "NOISE" else "IGNORED",
            "ai_summary": triage.get("summary"),
            "ai_notes": triage.get("notes"),
            "ai_questions": triage.get("ai_questions", []),
        },
    )
    action_items = set_email_action_items(message["id"], triage.get("action_items") or [])
    draft = None
    if triage.get("reply_needed") and triage.get("reply_body"):
        draft = upsert_email_draft(
            message["id"],
            subject=triage.get("reply_subject") or f"Re: {record.subject or 'Update'}",
            body_text=triage["reply_body"],
            body_html=triage.get("reply_body_html"),
            provider=(account or {}).get("provider") or "gmail",
            status="PENDING",
        )
        update_email_message_status(message["id"], "DRAFTED")
        update_email_message_status(message["id"], "DRAFTED")
    return {"message": message, "action_items": action_items, "draft": draft}


def refine_draft_with_ai(draft_text: str, user_instructions: str) -> str | None:
    if not check_and_increment_daily_llm_usage(limit=1000):
        logger.warning("Groq daily quota full. Skipping draft refinement.")
        return None
        
    user_message = f"Current Draft:\n{draft_text}\n\nInstructions to improve/edit:\n{user_instructions}\n\nRewritten Draft:"
    for _, client in _groq_clients():
        for attempt in range(2):
            try:
                completion = client.chat.completions.create(
                    model="llama-3.3-70b-versatile",
                    messages=[
                        {"role": "system", "content": "You are a professional operations assistant. Rewrite the provided email draft exactly according to the user's instructions. Output ONLY the email body text. Do not add any conversational filler like 'Here is the rewritten draft'."},
                        {"role": "user", "content": user_message},
                    ],
                    temperature=0.3,
                    max_completion_tokens=1000
                )
                return completion.choices[0].message.content
            except Exception as exc:
                logger.warning(f"Groq refine attempt {attempt} failed: {exc}")
    return None


def update_email_message_status(message_id: int, status: str) -> None:
    conn = None
    try:
        conn = sqlite3.connect(Path(settings.db_path), check_same_thread=False, timeout=30)
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("UPDATE email_messages SET status = ?, updated_at = ? WHERE id = ?", (status.upper(), _now(), message_id))
        conn.commit()
    finally:
        if conn is not None:
            conn.close()


def import_email_batch(account_id: int, messages: Iterable[dict[str, Any]], *, source: str = "manual") -> dict[str, Any]:
    account = get_email_account(account_id)
    if not account:
        raise RuntimeError("Email account not found")
    run = create_email_triage_run(account_id, message=f"{source} import started")
    saved_messages: list[dict[str, Any]] = []
    drafted_count = 0
    classified_count = 0
    scanned_count = 0
    max_received_ts = 0.0
    try:
        for raw in messages:
            scanned_count += 1
            record = _record_from_mapping(account_id, raw)
            
            # Record latest timestamp for sync cursor
            if raw.get("internalDate"):
                try:
                    ts = float(raw["internalDate"]) / 1000.0
                    if ts > max_received_ts:
                        max_received_ts = ts
                except (ValueError, TypeError):
                    pass

            # Deduplication Guard
            if is_email_processed(record.provider_message_id):
                continue
                
            known_entity = match_crm_entity(sender_email=record.sender_email, sender_name=record.sender_name, sender_domain=record.sender_domain)
            triage = process_incoming_email(record, known_entity=known_entity)
            if triage.get("status") == "SKIPPED":
                continue
                
            saved = _store_triaged_record(record, triage)
            mark_email_processed(record.provider_message_id, account_id)
            
            saved_messages.append(saved)
            classified_count += 1
            if saved.get("draft"):
                drafted_count += 1
                
        # Update cursor
        new_cursor = str(int(max_received_ts)) if max_received_ts > 0 else account.get("sync_cursor")
        update_email_account(account_id, last_sync_at=_now(), sync_cursor=new_cursor)
        
        update_email_triage_run(
            run["id"],
            status="success",
            finished_at=_now(),
            scanned_count=scanned_count,
            classified_count=classified_count,
            drafted_count=drafted_count,
            message=f"Imported {scanned_count} emails",
        )
        return {"run": run, "messages": saved_messages, "scanned_count": scanned_count, "classified_count": classified_count, "drafted_count": drafted_count}
    except Exception as exc:
        update_email_triage_run(
            run["id"],
            status="failed",
            finished_at=_now(),
            scanned_count=scanned_count,
            classified_count=classified_count,
            drafted_count=drafted_count,
            error=str(exc),
            message="Email import failed",
        )
        raise


def _load_gmail_service() -> Any:
    token_path = settings.gmail_token_json
    if not token_path:
        raise RuntimeError("GMAIL_TOKEN_JSON is not configured")
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise RuntimeError("Gmail API dependencies are not installed") from exc
    creds = Credentials.from_authorized_user_file(str(token_path), ["https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/gmail.compose"])
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        token_path.write_text(creds.to_json(), encoding="utf-8")
    if not creds.valid:
        raise RuntimeError("Gmail credentials are invalid")
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def fetch_recent_gmail_messages(account_id: int, *, limit: int = 50, lookback_hours: int | None = None) -> list[dict[str, Any]]:
    account = get_email_account(account_id)
    if not account:
        raise RuntimeError("Email account not found")
    service = _load_gmail_service()
    
    last_sync = account.get("sync_cursor")
    if last_sync and last_sync.isdigit():
        query = f"in:inbox after:{int(last_sync)}"
    else:
        hours = max(1, int(lookback_hours or settings.module2_lookback_hours))
        query = f"in:inbox newer_than:{max(1, math.ceil(hours / 24))}d"
        
    response = service.users().messages().list(userId="me", q=query, maxResults=min(max(limit, 1), 100)).execute()
    messages = response.get("messages") or []
    records: list[dict[str, Any]] = []
    for item in messages[:limit]:
        message = service.users().messages().get(userId="me", id=item["id"], format="full").execute()
        record = gmail_message_to_record(account_id, message)
        records.append(
            {
                "provider_message_id": record.provider_message_id,
                "thread_id": record.thread_id,
                "sender_email": record.sender_email,
                "sender_name": record.sender_name,
                "sender_domain": record.sender_domain,
                "subject": record.subject,
                "snippet": record.snippet,
                "body_text": record.body_text,
                "body_html": record.body_html,
                "received_at": record.received_at,
                "raw_json": record.raw_json,
            }
        )
    return records


def sync_gmail_account(account_id: int, *, limit: int = 50, lookback_hours: int | None = None) -> dict[str, Any]:
    account = get_email_account(account_id)
    if not account:
        raise RuntimeError("Email account not found")
    if (account.get("provider") or "gmail").lower() != "gmail":
        raise RuntimeError("Email account is not configured for Gmail sync")
    messages = fetch_recent_gmail_messages(account_id, limit=limit, lookback_hours=lookback_hours)
    return import_email_batch(account_id, messages, source="gmail")


def push_draft_to_gmail(draft_id: int) -> dict[str, Any]:
    """Push a local draft to the Gmail Drafts folder.

    Creates a new draft in Gmail via the API and stores the
    ``provider_draft_id`` back in the database so we can track it.
    """
    draft = get_email_draft(draft_id)
    if not draft:
        raise RuntimeError("Draft not found")
    message = get_email_message(draft["message_id"])
    if not message:
        raise RuntimeError("Parent email message not found")

    service = _load_gmail_service()

    # Build the RFC 2822 email message
    email_msg = EmailMessage()
    email_msg["To"] = message.get("sender_email") or ""
    email_msg["Subject"] = draft.get("subject") or f"Re: {message.get('subject') or 'Follow-up'}"
    if message.get("provider_message_id"):
        email_msg["In-Reply-To"] = message["provider_message_id"]
        email_msg["References"] = message["provider_message_id"]

    if draft.get("body_html"):
        email_msg.set_content(draft.get("body_text") or "")
        email_msg.add_alternative(draft["body_html"], subtype="html")
    else:
        email_msg.set_content(draft.get("body_text") or "")

    raw = base64.urlsafe_b64encode(email_msg.as_bytes()).decode("ascii")

    body: dict[str, Any] = {"message": {"raw": raw}}
    if message.get("thread_id"):
        body["message"]["threadId"] = message["thread_id"]

    # If we already pushed this draft before, update it; otherwise create new
    if draft.get("provider_draft_id"):
        result = service.users().drafts().update(
            userId="me", id=draft["provider_draft_id"], body=body
        ).execute()
    else:
        result = service.users().drafts().create(userId="me", body=body).execute()

    provider_draft_id = result.get("id") or ""
    update_email_draft(draft_id, provider_draft_id=provider_draft_id, status="APPROVED")
    logger.info(
        "Draft pushed to Gmail",
        extra={"draft_id": draft_id, "provider_draft_id": provider_draft_id, "subject": draft.get("subject")},
    )
    return {"draft_id": draft_id, "provider_draft_id": provider_draft_id, "status": "APPROVED"}


def send_gmail_draft(draft_id: int) -> dict[str, Any]:
    """Send a draft via the Gmail API.

    The draft must first be pushed to Gmail (i.e. have a ``provider_draft_id``).
    If it hasn't been pushed yet, we push it first, then send.
    """
    draft = get_email_draft(draft_id)
    if not draft:
        raise RuntimeError("Draft not found")

    # Ensure the draft exists in Gmail
    if not draft.get("provider_draft_id"):
        push_result = push_draft_to_gmail(draft_id)
        provider_draft_id = push_result["provider_draft_id"]
    else:
        provider_draft_id = draft["provider_draft_id"]

    service = _load_gmail_service()
    result = service.users().drafts().send(
        userId="me", body={"id": provider_draft_id}
    ).execute()

    sent_message_id = result.get("id") or ""
    update_email_draft(draft_id, status="SENT")
    update_email_message_status(draft["message_id"], "REPLIED")
    logger.info(
        "Draft sent via Gmail",
        extra={"draft_id": draft_id, "sent_message_id": sent_message_id, "subject": draft.get("subject")},
    )
    return {"draft_id": draft_id, "sent_message_id": sent_message_id, "status": "SENT"}


def retriage_messages(message_ids: list[int]) -> list[dict[str, Any]]:
    """Re-run triage on a batch of existing messages."""
    results: list[dict[str, Any]] = []
    for message_id in message_ids:
        message = get_email_message(message_id)
        if not message:
            results.append({"message_id": message_id, "error": "not found"})
            continue
        record = EmailRecord(
            account_id=message["account_id"],
            provider_message_id=message["provider_message_id"],
            thread_id=message.get("thread_id"),
            sender_email=message.get("sender_email"),
            sender_name=message.get("sender_name"),
            sender_domain=message.get("sender_domain"),
            subject=message.get("subject"),
            snippet=message.get("snippet"),
            body_text=message.get("body_text"),
            body_html=message.get("body_html"),
            received_at=message.get("received_at"),
            raw_json=message.get("raw_json") if isinstance(message.get("raw_json"), dict) else {},
        )
        known_entity = match_crm_entity(
            sender_email=record.sender_email,
            sender_name=record.sender_name,
            sender_domain=record.sender_domain,
        )
        triage = triage_email_record(record, known_entity=known_entity)
        saved = _store_triaged_record(record, triage)
        results.append({"message_id": message_id, "category": triage["category"], "confidence": triage.get("confidence"), "reply_needed": triage.get("reply_needed")})
    return results

