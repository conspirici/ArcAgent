from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from backend.module2_service import EmailRecord, import_email_batch, list_crm_entities, list_email_action_items, list_email_accounts, list_email_drafts, list_email_messages, list_email_triage_runs, match_crm_entity, sync_gmail_account, triage_email_record, upsert_crm_entity, upsert_email_draft, upsert_email_message, set_email_action_items
from backend.module2_store import get_email_account, get_email_message, get_email_overview, update_email_account

router = APIRouter(prefix="/api/email", tags=["module2"])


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
    triage = triage_email_record(record, known_entity=known_entity)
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
    from backend.module2_store import set_email_action_items

    set_email_action_items(updated["id"], triage.get("action_items") or [])
    draft = None
    if triage.get("reply_needed") or payload.force_refresh:
        draft = upsert_email_draft(
            updated["id"],
            subject=triage.get("reply_subject") or f"Re: {record.subject or 'Update'}",
            body_text=triage.get("reply_body") or "",
            body_html=triage.get("reply_body_html"),
            provider=(account or {}).get("provider") or "gmail",
            status="PENDING",
        )
    return {"ok": True, "message": updated, "draft": draft, "triage": triage}


@router.get("/drafts")
async def get_drafts(account_id: int | None = None, status: str | None = None, limit: int = Query(default=200, ge=1, le=500)) -> dict[str, Any]:
    return {"ok": True, "drafts": list_email_drafts(account_id=account_id, status=status, limit=limit)}


@router.get("/action-items")
async def get_action_items(message_id: int | None = None, status: str | None = None) -> dict[str, Any]:
    return {"ok": True, "action_items": list_email_action_items(message_id=message_id, status=status)}


@router.get("/runs")
async def get_runs(account_id: int | None = None, limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    return {"ok": True, "runs": list_email_triage_runs(limit=limit, account_id=account_id)}
