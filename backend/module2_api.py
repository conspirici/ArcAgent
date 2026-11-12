from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Depends
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from backend.db import get_session
from backend.logging_utils import get_logger
from google_auth_oauthlib.flow import Flow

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
    update_email_message_status,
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
    upsert_email_account,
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

@router.post("/messages/{message_id}/release-hold")
async def release_message_hold(message_id: int) -> dict[str, Any]:
    message = update_email_message_status(message_id, "TRIAGED")
    if not message: raise HTTPException(status_code=404, detail="Message not found")
    return {"ok": True, "message": message}

@router.post("/messages/{message_id}/restore")
async def restore_message(message_id: int) -> dict[str, Any]:
    message = update_email_message_status(message_id, "TRIAGED")
    if not message: raise HTTPException(status_code=404, detail="Message not found")
    return {"ok": True, "message": message}

@router.delete("/messages/{message_id}")
async def delete_message(message_id: int) -> dict[str, Any]:
    from sqlalchemy import select
    from backend.models import EmailDraft
    from backend.db import SessionLocal
    from backend.module2_service import delete_gmail_draft
    
    with SessionLocal() as session:
        drafts = session.execute(select(EmailDraft).where(EmailDraft.message_id == message_id)).scalars().all()
        for draft in drafts:
            if draft.provider_draft_id:
                try:
                    import asyncio
                    await asyncio.to_thread(delete_gmail_draft, draft.id)
                except Exception:
                    pass

    message = update_email_message_status(message_id, "DELETED")
    if not message: raise HTTPException(status_code=404, detail="Message not found")
    return {"ok": True, "message": message}


@router.delete("/messages/{message_id}/permanent")
async def permanently_delete_message(message_id: int, session: Session = Depends(get_session)) -> dict[str, Any]:
    """Bin's "Delete Forever" — an actual row delete, unlike the soft-delete
    above. EmailDraft/EmailActionItem cascade via their FK's ON DELETE CASCADE."""
    from backend.models import EmailMessage

    message = session.get(EmailMessage, message_id)
    if not message:
        raise HTTPException(status_code=404, detail="Message not found")
    session.delete(message)
    session.commit()
    return {"ok": True}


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
    except Exception as exc:
        if "invalid_grant" in str(exc):
            from backend.db import SessionLocal, update_email_account
            # Mark account as disconnected
            with SessionLocal() as db:
                update_email_account(db, account_id, active=False)
            raise HTTPException(status_code=401, detail="Google authentication expired. Please re-connect your Gmail account.")
        # The raw exception (Google API errors, stack details) is for the
        # logs, not the person clicking Sync.
        get_logger("arcagent.module2").exception("Gmail sync failed for account %s", account_id)
        raise HTTPException(status_code=500, detail="Sync didn't finish. Please try again in a moment.") from exc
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
    triage = process_incoming_email(record, known_entity=known_entity, user_instructions=payload.user_instructions, is_manual_draft=True, own_display_name=(account or {}).get("display_name"))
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
            "matched_entity_kind": triage.get("matched_entity_kind"),
            "reply_needed": triage.get("reply_needed"),
            "status": "DRAFTED" if triage.get("reply_body") else message.get("status") or "TRIAGED",
            "ai_summary": triage.get("summary"),
            "ai_notes": triage.get("notes"),
            "ai_questions": triage.get("ai_questions", []),
        },
    )
    set_email_action_items(updated["id"], triage.get("action_items") or [])
    draft = None
    from backend.notification_api import create_notification
    if triage.get("reply_body"):
        draft = upsert_email_draft(
            updated["id"],
            subject=triage.get("reply_subject") or f"Re: {record.subject or 'Update'}",
            body_text=triage.get("reply_body") or "",
            body_html=triage.get("reply_body_html"),
            provider=account.get("provider", "gmail"),
            status="PENDING",
        )
        updated["status"] = "DRAFTED"
        create_notification(
            title="Draft Ready",
            message=f"AI has prepared a draft for '{record.subject}'.",
            type="draft_ready",
            action_url="/triage"
        )
    else:
        # If there's no reply body, it stays in TRIAGED (or HOLD)
        updated["status"] = message.get("status") or "TRIAGED"
        if triage.get("ai_questions"):
            create_notification(
                title="AI Needs Input",
                message=f"AI has questions before drafting a reply for '{record.subject}'.",
                type="ai_question",
                action_url="/triage"
            )
        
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
        from backend.module2_store import update_email_message_status
        update_email_message_status(draft["message_id"], "SAVED_TO_DRAFTS")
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
    update_email_message_status(draft["message_id"], "TRIAGED")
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

# In-process, so the API must run as a single worker process until this moves
# to Redis (the callback can land on a different process than /oauth/url).
OAUTH_SESSIONS = _TTLDict(ttl_seconds=600)  # Auto-expire after 10 minutes

GMAIL_OAUTH_SCOPES = [
    'https://www.googleapis.com/auth/gmail.readonly',
    'https://www.googleapis.com/auth/gmail.compose',
    'https://www.googleapis.com/auth/gmail.send',
    # Module 5 (FR-5.1): calendar read scope, same Google Cloud
    # project/OAuth grant as Gmail — requires re-consent once for
    # any EmailAccount whose stored token predates this change.
    'https://www.googleapis.com/auth/calendar.readonly',
    # Module 6 (FR-6.1): Drive access for deliverable generation,
    # reusing this same OAuth grant instead of the service account
    # deliverable_generator.py originally used — a bare service
    # account has 0 bytes of its own Drive storage and can't upload
    # into a regular personal-Drive folder (storageQuotaExceeded)
    # without Google Workspace + Shared Drives. Broader than
    # drive.file: finding a pre-existing, human-created client
    # folder requires listing folders this app didn't create.
    # Requires re-consent (reconnect Gmail) for any EmailAccount
    # whose stored token predates this change.
    'https://www.googleapis.com/auth/drive',
]


def _gmail_oauth_flow() -> Flow:
    from backend.settings import settings

    client_secret = settings.gmail_client_secret_json
    if not client_secret or not client_secret.exists():
        raise HTTPException(status_code=500, detail="Gmail OAuth client secret is not configured (GMAIL_CLIENT_SECRET_JSON).")
    redirect_uri = settings.google_oauth_redirect_uri
    if redirect_uri.startswith("http://"):
        # oauthlib refuses plain-http redirect URIs; only local dev uses one.
        os.environ['OAUTHLIB_INSECURE_TRANSPORT'] = '1'
    return Flow.from_client_secrets_file(str(client_secret), scopes=GMAIL_OAUTH_SCOPES, redirect_uri=redirect_uri)


@router.get("/oauth/url")
async def oauth_url() -> dict[str, Any]:
    """Returns the Google consent URL for connecting (or re-consenting) a
    Gmail account. Authenticated like the rest of this router — the frontend
    fetches it with the Firebase token, then navigates to it — so only
    signed-in users can start the flow. The callback below stays public (it's
    Google redirecting the browser) and trusts only states issued here."""
    flow = _gmail_oauth_flow()
    auth_url, state = flow.authorization_url(prompt="consent", access_type="offline", include_granted_scopes='true')
    OAUTH_SESSIONS[state] = flow
    return {"ok": True, "url": auth_url}


# Mounted without the Firebase dependency (see main.py): Google's redirect
# carries no bearer token.
public_router = APIRouter(tags=["module2"])


@public_router.get("/auth/google/callback")
def auth_google_callback(code: str, state: str) -> RedirectResponse:
    from googleapiclient.discovery import build
    from backend.settings import settings

    flow = OAUTH_SESSIONS.pop(state, None)
    if not flow:
        raise HTTPException(status_code=400, detail="Invalid or expired OAuth state")

    flow.fetch_token(code=code)
    creds = flow.credentials

    if settings.gmail_token_json:
        settings.gmail_token_json.write_text(creds.to_json(), encoding="utf-8")

    service = build("gmail", "v1", credentials=creds, cache_discovery=False)
    profile = service.users().getProfile(userId="me").execute()
    email_address = profile.get("emailAddress")

    if email_address:
        upsert_email_account(
            provider="gmail",
            email_address=email_address,
            display_name=email_address.split("@")[0],
            active=1,
            sync_enabled=1,
            metadata={
                "token": creds.token,
                "refresh_token": creds.refresh_token,
                "token_uri": creds.token_uri,
                "client_id": creds.client_id,
                "client_secret": creds.client_secret,
                "scopes": creds.scopes
            }
        )

    return RedirectResponse(f"{settings.public_web_url}/triage")
from pydantic import BaseModel
class CreateLeadRequest(BaseModel):
    category: str = "Lead"
    email: str
    company_name: str | None = None
    contact_name: str | None = None
    pipeline_stage: str = "New Referral"

@router.post("/messages/{message_id}/create-lead")
async def create_lead_from_message(message_id: int, payload: CreateLeadRequest, session: Session = Depends(get_session)) -> dict[str, Any]:
    from sqlalchemy import select
    from backend.models import EmailMessage, Lead

    message = session.execute(select(EmailMessage).where(EmailMessage.id == message_id)).scalars().first()
    if not message:
        raise HTTPException(status_code=404, detail="Message not found")

    # Module 4's auto-intake (lead_intake.maybe_create_lead_from_email) already
    # creates a Lead for most unmatched LEAD-category senders during sync — this
    # manual path is the fallback for cases that slipped past it, so dedup by
    # email (Lead.email is unique) instead of blindly inserting a duplicate.
    existing = session.execute(select(Lead).where(Lead.email == payload.email)).scalars().first()
    if existing:
        lead = existing
    else:
        now = datetime.now(timezone.utc)
        lead = Lead(
            company_name=payload.company_name,
            contact_name=payload.contact_name,
            email=payload.email,
            pipeline_stage=payload.pipeline_stage,
            source="email_triage_manual",
            date_entered_status=now,
            last_activity_at=now,
        )
        session.add(lead)
        session.flush()

    message.matched_entity_id = lead.id
    message.matched_entity_kind = "LEAD"
    session.commit()

    return {"ok": True, "entity_id": lead.id, "lead": {"id": lead.id, "email": lead.email, "company_name": lead.company_name, "pipeline_stage": lead.pipeline_stage}}

@router.post("/messages/{message_id}/hold")
async def hold_message(message_id: int) -> dict[str, Any]:
    from backend.module2_store import update_email_message_status
    message = update_email_message_status(message_id, "HOLD")
    return {"ok": True, "message": message}

@router.get("/messages-counts")
async def get_messages_counts(account_id: int | None = None, session: Session = Depends(get_session)) -> dict[str, Any]:
    from sqlalchemy import select, func
    from backend.models import EmailMessage
    stmt = select(EmailMessage.status, func.count()).group_by(EmailMessage.status)
    if account_id:
        stmt = stmt.where(EmailMessage.account_id == account_id)
    result = session.execute(stmt).all()
    counts = {status: count for status, count in result}
    return {
        "ok": True,
        "counts": {
            "REVIEW": counts.get("TRIAGED", 0),
            "SEND": counts.get("DRAFTED", 0),
            "DRAFTS": counts.get("SAVED_TO_DRAFTS", 0),
            "HOLD": counts.get("HOLD", 0),
            "BIN": counts.get("DELETED", 0),
        }
    }
