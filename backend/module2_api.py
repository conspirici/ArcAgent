from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from backend.module2_service import (
    EmailRecord,
    delete_crm_entity,
    get_crm_entity,
    import_email_batch,
    list_crm_entities,
    list_email_accounts,
    list_email_action_items,
    list_email_drafts,
    list_email_messages,
    list_email_triage_runs,
    match_crm_entity,
    push_draft_to_gmail,
    retriage_messages,
    send_gmail_draft,
    sync_gmail_account,
    process_incoming_email,
    update_email_action_item,
    update_email_draft,
    upsert_crm_entity,
    upsert_email_draft,
    upsert_email_message,
    set_email_action_items,
)
from backend.module2_store import (
    get_email_account,
    get_email_draft,
    get_email_message,
    get_email_overview,
    update_email_account,
)

router = APIRouter(prefix="/api/email", tags=["module2"])


# ─── Request Models ──────────────────────────────────────────────────────────


class EmailAccountCreate(BaseModel):
    provider: str = "gmail"
    email_address: str
    display_name: str | None = None
    active: bool = True
    sync_enabled: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


class EmailAccountUpdate(BaseModel):
    provider: str | None = None
    display_name: str | None = None
    active: bool | None = None
    sync_enabled: bool | None = None
    last_sync_at: str | None = None
    sync_cursor: str | None = None
    metadata_json: dict[str, Any] | None = None


class CRMEntityCreate(BaseModel):
    kind: str = "CLIENT"
    name: str | None = None
    email: str | None = None
    domain: str | None = None
    status: str = "ACTIVE"
    tier: str | None = None
    notes: str | None = None
    active: bool = True


class EmailMessagePayload(BaseModel):
    provider_message_id: str | None = None
    thread_id: str | None = None
    sender_email: str | None = None
    sender_name: str | None = None
    subject: str | None = None
    snippet: str | None = None
    body_text: str | None = None
    body_html: str | None = None
    received_at: str | None = None
    raw_json: dict[str, Any] | None = None


class EmailImportRequest(BaseModel):
    account_id: int
    messages: list[EmailMessagePayload]


class EmailSyncRequest(BaseModel):
    limit: int = 50
    lookback_hours: int | None = None


class EmailDraftRequest(BaseModel):
    force_refresh: bool = False
    user_instructions: str | None = None


class DraftEditRequest(BaseModel):
    subject: str | None = None
    body_text: str | None = None
    body_html: str | None = None


class DraftRefineRequest(BaseModel):
    instructions: str


class ActionItemUpdate(BaseModel):
    status: str | None = None
    priority: str | None = None


class ReTriageRequest(BaseModel):
    message_ids: list[int]


# ─── Overview & Accounts ────────────────────────────────────────────────────


@router.get("/overview")
async def overview() -> dict[str, Any]:
    return {"ok": True, "overview": get_email_overview()}


@router.get("/accounts")
async def get_accounts() -> dict[str, Any]:
    return {"ok": True, "accounts": list_email_accounts()}


@router.post("/accounts")
async def create_account(payload: EmailAccountCreate) -> dict[str, Any]:
    from backend.module2_store import upsert_email_account

    account = upsert_email_account(
        provider=payload.provider,
        email_address=payload.email_address,
        display_name=payload.display_name,
        active=int(payload.active),
        sync_enabled=int(payload.sync_enabled),
        metadata=payload.metadata,
    )
    return {"ok": True, "account": account}


@router.patch("/accounts/{account_id}")
async def patch_account(account_id: int, payload: EmailAccountUpdate) -> dict[str, Any]:
    account = update_email_account(account_id, **payload.model_dump(exclude_unset=True))
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    return {"ok": True, "account": account}


@router.delete("/accounts/{account_id}")
async def delete_account(account_id: int) -> dict[str, Any]:
    from backend.module2_store import delete_email_account

    account = get_email_account(account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    delete_email_account(account_id)
    return {"ok": True}


# ─── CRM Entities ────────────────────────────────────────────────────────────


@router.get("/entities")
async def get_entities(kind: str | None = None) -> dict[str, Any]:
    return {"ok": True, "entities": list_crm_entities(kind=kind)}


@router.post("/entities")
async def create_entity(payload: CRMEntityCreate) -> dict[str, Any]:
    entity = upsert_crm_entity(
        kind=payload.kind,
        name=payload.name,
        email=payload.email,
        domain=payload.domain,
        status=payload.status,
        tier=payload.tier,
        notes=payload.notes,
        active=int(payload.active),
    )
    return {"ok": True, "entity": entity}


@router.delete("/entities/{entity_id}")
async def remove_entity(entity_id: int) -> dict[str, Any]:
    entity = get_crm_entity(entity_id)
    if not entity:
        raise HTTPException(status_code=404, detail="Entity not found")
    delete_crm_entity(entity_id)
    return {"ok": True}


# ─── Email Messages ──────────────────────────────────────────────────────────


@router.get("/messages")
async def get_messages(
    account_id: int | None = None,
    category: str | None = None,
    status: str | None = None,
    needs_reply: bool | None = None,
    limit: int = Query(default=200, ge=1, le=500),
) -> dict[str, Any]:
    return {
        "ok": True,
        "messages": list_email_messages(account_id=account_id, category=category, status=status, needs_reply=needs_reply, limit=limit),
    }


@router.get("/messages/{message_id}")
async def get_message(message_id: int) -> dict[str, Any]:
    message = get_email_message(message_id)
    if not message:
        raise HTTPException(status_code=404, detail="Message not found")
    return {"ok": True, "message": message}


# ─── Import & Sync ───────────────────────────────────────────────────────────


@router.post("/import")
async def import_messages(payload: EmailImportRequest) -> dict[str, Any]:
    messages = [item.model_dump(exclude_none=True) for item in payload.messages]
    result = import_email_batch(payload.account_id, messages, source="manual")
    return {"ok": True, **result}


@router.post("/accounts/{account_id}/sync")
async def sync_account(account_id: int, payload: EmailSyncRequest) -> dict[str, Any]:
    account = get_email_account(account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    try:
        result = await asyncio.to_thread(sync_gmail_account, account_id, limit=payload.limit, lookback_hours=payload.lookback_hours)
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    return {"ok": True, **result}


# ─── Draft Generation & Management ───────────────────────────────────────────


@router.post("/messages/{message_id}/draft")
async def generate_draft(message_id: int, payload: EmailDraftRequest) -> dict[str, Any]:
    message = get_email_message(message_id)
    if not message:
        raise HTTPException(status_code=404, detail="Message not found")
    account = get_email_account(message["account_id"])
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
        raw_json=message.get("raw_json") or {},
    )
    known_entity = match_crm_entity(sender_email=record.sender_email, sender_name=record.sender_name, sender_domain=record.sender_domain)
    triage = process_incoming_email(record, known_entity=known_entity, user_instructions=payload.user_instructions)
    updated = upsert_email_message(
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
            "status": "DRAFTED" if triage.get("reply_needed") else message.get("status") or "TRIAGED",
            "ai_summary": triage.get("summary"),
            "ai_notes": triage.get("notes"),
        },
    )
    set_email_action_items(updated["id"], triage.get("action_items") or [])
    draft = None
    if triage.get("reply_needed") or payload.force_refresh or payload.user_instructions:
        draft = upsert_email_draft(
            updated["id"],
            subject=triage.get("reply_subject") or f"Re: {record.subject or 'Update'}",
            body_text=triage.get("reply_body") or "",
            body_html=triage.get("reply_body_html"),
            provider=account.get("provider", "gmail"),
            status="PENDING",
        )
        # Assuming we just drafted it, make sure status is DRAFTED
        updated["status"] = "DRAFTED"
    return {"ok": True, "draft": draft, "message": updated}


@router.post("/drafts/{draft_id}/refine")
async def refine_draft(draft_id: int, payload: DraftRefineRequest) -> dict[str, Any]:
    from backend.module2_service import refine_draft_with_ai
    draft = get_email_draft(draft_id)
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
        
    refined_text = refine_draft_with_ai(draft["body_text"], payload.instructions)
    if not refined_text:
        raise HTTPException(status_code=500, detail="Failed to refine draft using AI")
        
    updated = update_email_draft(draft_id, body_text=refined_text, body_html=refined_text.replace("\n", "<br>"))
    return {"ok": True, "draft": updated}


@router.get("/drafts")
async def get_drafts(account_id: int | None = None, status: str | None = None, limit: int = Query(default=200, ge=1, le=500)) -> dict[str, Any]:
    return {"ok": True, "drafts": list_email_drafts(account_id=account_id, status=status, limit=limit)}


@router.get("/drafts/{draft_id}")
async def get_draft_detail(draft_id: int) -> dict[str, Any]:
    draft = get_email_draft(draft_id)
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    return {"ok": True, "draft": draft}


@router.patch("/drafts/{draft_id}")
async def edit_draft(draft_id: int, payload: DraftEditRequest) -> dict[str, Any]:
    draft = get_email_draft(draft_id)
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    if draft.get("status") in ("SENT",):
        raise HTTPException(status_code=409, detail="Cannot edit a sent draft")
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return {"ok": True, "draft": draft}
    updated = update_email_draft(draft_id, **updates)
    return {"ok": True, "draft": updated}


@router.post("/drafts/{draft_id}/approve")
async def approve_draft(draft_id: int) -> dict[str, Any]:
    """Push draft to Gmail Drafts folder for review."""
    draft = get_email_draft(draft_id)
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    if draft.get("status") == "SENT":
        raise HTTPException(status_code=409, detail="Draft already sent")
    try:
        result = await asyncio.to_thread(push_draft_to_gmail, draft_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"ok": True, **result}


@router.post("/drafts/{draft_id}/send")
async def send_draft(draft_id: int) -> dict[str, Any]:
    """Send a draft via the Gmail API."""
    draft = get_email_draft(draft_id)
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    if draft.get("status") == "SENT":
        raise HTTPException(status_code=409, detail="Draft already sent")
    try:
        result = await asyncio.to_thread(send_gmail_draft, draft_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"ok": True, **result}


@router.post("/drafts/{draft_id}/reject")
async def reject_draft(draft_id: int) -> dict[str, Any]:
    draft = get_email_draft(draft_id)
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    if draft.get("status") == "SENT":
        raise HTTPException(status_code=409, detail="Cannot reject a sent draft")
    updated = update_email_draft(draft_id, status="REJECTED")
    return {"ok": True, "draft": updated}


# ─── Action Items ─────────────────────────────────────────────────────────────


@router.get("/action-items")
async def get_action_items(message_id: int | None = None, status: str | None = None) -> dict[str, Any]:
    return {"ok": True, "action_items": list_email_action_items(message_id=message_id, status=status)}


@router.patch("/action-items/{item_id}")
async def patch_action_item(item_id: int, payload: ActionItemUpdate) -> dict[str, Any]:
    updated = update_email_action_item(item_id, status=payload.status, priority=payload.priority)
    if not updated:
        raise HTTPException(status_code=404, detail="Action item not found")
    return {"ok": True, "action_item": updated}


# ─── Re-Triage ────────────────────────────────────────────────────────────────


@router.post("/retriage")
async def retriage(payload: ReTriageRequest) -> dict[str, Any]:
    if not payload.message_ids:
        raise HTTPException(status_code=400, detail="No message IDs provided")
    if len(payload.message_ids) > 50:
        raise HTTPException(status_code=400, detail="Maximum 50 messages per re-triage batch")
    results = await asyncio.to_thread(retriage_messages, payload.message_ids)
    return {"ok": True, "results": results}


# ─── Triage Runs ──────────────────────────────────────────────────────────────


@router.get("/runs")
async def get_runs(account_id: int | None = None, limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    return {"ok": True, "runs": list_email_triage_runs(limit=limit, account_id=account_id)}


# ─── OAuth Flow ──────────────────────────────────────────────────────────────

import time as _time

class _TTLDict:
    """Simple dict with automatic expiration of entries."""
    def __init__(self, ttl_seconds: int = 600):
        self._data: dict = {}
        self._ttl = ttl_seconds

    def __setitem__(self, key, value):
        self._cleanup()
        self._data[key] = (value, _time.time())

    def __getitem__(self, key):
        self._cleanup()
        return self._data[key][0]

    def get(self, key, default=None):
        self._cleanup()
        entry = self._data.get(key)
        return entry[0] if entry else default

    def pop(self, key, *args):
        entry = self._data.pop(key, None)
        return entry[0] if entry else (args[0] if args else None)

    def _cleanup(self):
        now = _time.time()
        expired = [k for k, (_, ts) in self._data.items() if now - ts > self._ttl]
        for k in expired:
            del self._data[k]

OAUTH_SESSIONS = _TTLDict(ttl_seconds=600)  # Auto-expire after 10 minutes

@router.get("/oauth/login")
async def oauth_login() -> RedirectResponse:
    from google_auth_oauthlib.flow import Flow
    from backend.settings import settings

    if not settings.gmail_client_secret_json or not settings.gmail_client_secret_json.exists():
        raise HTTPException(status_code=500, detail="OAuth Client Secret is not configured.")

    flow = Flow.from_client_secrets_file(
        str(settings.gmail_client_secret_json),
        scopes=["https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/gmail.compose"],
        redirect_uri="http://localhost:8000/auth/google/callback"
    )

    auth_url, state = flow.authorization_url(prompt="consent", access_type="offline")
    OAUTH_SESSIONS[state] = flow
    return RedirectResponse(auth_url)
