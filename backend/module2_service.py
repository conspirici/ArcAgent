from __future__ import annotations

import base64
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
    create_email_triage_run,
    get_email_account,
    get_email_message,
    get_email_overview,
    list_crm_entities,
    list_email_accounts,
    list_email_action_items,
    list_email_drafts,
    list_email_messages,
    match_crm_entity,
    set_email_action_items,
    update_email_account,
    update_email_triage_run,
    upsert_crm_entity,
    upsert_email_draft,
    upsert_email_message,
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


def _build_prompt(record: EmailRecord, known_entity: dict[str, Any] | None, seed: dict[str, Any]) -> str:
    entity_block = json.dumps(known_entity or {}, ensure_ascii=False, indent=2)
    seed_block = json.dumps(seed, ensure_ascii=False, indent=2)
    message_block = json.dumps(
        {
            "sender_email": record.sender_email,
            "sender_name": record.sender_name,
            "sender_domain": record.sender_domain,
            "subject": record.subject,
            "snippet": record.snippet,
            "body_text": _clip(record.body_text or ""),
            "body_html": _clip(record.body_html or "", 8000),
            "received_at": record.received_at,
        },
        ensure_ascii=False,
        indent=2,
    )
    return textwrap.dedent(
        f"""
        You are a strict email triage engine for a business operations system.

        Use only the evidence in the email. Do not hallucinate. If a field is unavailable, use null.
        Return JSON only. No markdown. No extra commentary.

        Allowed categories: CLIENT, LEAD, DISTRIBUTOR, VENDOR, INTERNAL, NOISE.

        Known entity context:
        {entity_block}

        Heuristic seed:
        {seed_block}

        Email record:
        {message_block}

        Required JSON schema:
        {json.dumps(EMAIL_STRICT_SCHEMA, indent=2)}

        Output keys:
        category, subcategory, confidence, summary, reply_needed, reply_subject, reply_body, action_items, notes
        """
    ).strip()


def _normalize_triage_result(data: dict[str, Any], record: EmailRecord, seed: dict[str, Any], known_entity: dict[str, Any] | None) -> dict[str, Any]:
    category = _normalize_category(data.get("category") or seed.get("category"))
    reply_needed = bool(data.get("reply_needed", seed.get("reply_needed")))
    summary = _clean_text(str(data.get("summary") or seed.get("summary") or _subject_text(record) or _body_text(record)[:240]))
    confidence = data.get("confidence", seed.get("confidence", 0.5))
    try:
        confidence = float(confidence)
    except Exception:
        confidence = float(seed.get("confidence", 0.5))
    action_items = data.get("action_items") if isinstance(data.get("action_items"), list) else seed.get("action_items", [])
    normalized_items: list[dict[str, Any]] = []
    for item in action_items or []:
        if not isinstance(item, dict):
            continue
        task = str(item.get("task") or item.get("action") or item.get("text") or "").strip()
        if not task:
            continue
        normalized_items.append(
            {
                "task": task,
                "priority": str(item.get("priority") or "medium").strip().lower(),
                "due_hint": item.get("due_hint") or item.get("due") or item.get("deadline"),
            }
        )
    notes = _clean_text(str(data.get("notes") or seed.get("notes") or ""))
    reply_subject = data.get("reply_subject") if data.get("reply_subject") is not None else seed.get("reply_subject")
    reply_body = data.get("reply_body") if data.get("reply_body") is not None else seed.get("reply_body")
    reply_body_html = data.get("reply_body_html") if data.get("reply_body_html") is not None else seed.get("reply_body_html")
    if reply_needed and not reply_body:
        draft = _build_fallback_draft(record, summary)
        reply_subject = reply_subject or draft["reply_subject"]
        reply_body = draft["reply_body"]
        reply_body_html = draft["reply_body_html"]
    return {
        "category": category,
        "subcategory": data.get("subcategory") or seed.get("subcategory"),
        "confidence": confidence,
        "summary": summary,
        "reply_needed": reply_needed,
        "reply_subject": reply_subject,
        "reply_body": reply_body,
        "reply_body_html": reply_body_html,
        "action_items": normalized_items,
        "notes": notes,
        "matched_entity_id": seed.get("matched_entity_id") or (known_entity.get("id") if known_entity else None),
        "matched_entity_kind": seed.get("matched_entity_kind") or (known_entity.get("kind") if known_entity else None),
    }


def _call_groq_for_triage(record: EmailRecord, known_entity: dict[str, Any] | None, seed: dict[str, Any]) -> dict[str, Any] | None:
    model_name = settings.module2_triage_model
    daily_cap = settings.groq_max_calls_per_day
    since_iso = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")
    if count_usage("groq", since_iso=since_iso) >= daily_cap:
        raise RuntimeError("Groq daily quota cap reached")

    prompt = _build_prompt(record, known_entity, seed)
    last_raw = ""
    for _, client in _groq_clients():
        for attempt in range(2):
            try:
                log_usage("groq", model_name, kind="email_triage")
                completion = client.chat.completions.create(
                    model=model_name,
                    messages=[
                        {"role": "system", "content": "You output only valid JSON and nothing else."},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0,
                    top_p=1,
                    max_completion_tokens=2048,
                    response_format={"type": "json_object"},
                )
                last_raw = completion.choices[0].message.content or ""
                parsed = _extract_json(last_raw)
                if parsed:
                    return parsed
            except Exception as exc:
                last_raw = str(exc)
                if "429" in str(exc):
                    break
        logger.warning("Module 2 triage model failed", extra={"error": last_raw, "sender": record.sender_email, "subject": record.subject})
    return None


def triage_email_record(record: EmailRecord, *, known_entity: dict[str, Any] | None = None) -> dict[str, Any]:
    seed = _email_rule_score(record, known_entity=known_entity)
    needs_model = seed["reply_needed"] or seed["category"] in {"CLIENT", "LEAD"} or seed["confidence"] < 0.8
    if needs_model:
        result = _call_groq_for_triage(record, known_entity, seed)
        if result:
            return _normalize_triage_result(result, record, seed, known_entity)
    return _normalize_triage_result({}, record, seed, known_entity)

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
    return {"message": message, "action_items": action_items, "draft": draft}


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
    try:
        for raw in messages:
            scanned_count += 1
            record = _record_from_mapping(account_id, raw)
            known_entity = match_crm_entity(sender_email=record.sender_email, sender_name=record.sender_name, sender_domain=record.sender_domain)
            triage = triage_email_record(record, known_entity=known_entity)
            saved = _store_triaged_record(record, triage)
            saved_messages.append(saved)
            classified_count += 1
            if saved.get("draft"):
                drafted_count += 1
        update_email_account(account_id, last_sync_at=_now(), sync_cursor=str(datetime.now(timezone.utc).timestamp()))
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

