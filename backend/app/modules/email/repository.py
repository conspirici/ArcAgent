from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from sqlalchemy import select, update, delete, or_, func, desc
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from backend.app.core.settings import settings
from backend.app.core.models import (
    CrmEntity, EmailAccount, EmailMessage, EmailDraft, EmailActionItem,
    EmailTriageRun, EmailProcessed, LlmDailyUsage
)

from backend.app.core.database import SessionLocal

def get_session() -> Session:
    return SessionLocal()

def _now() -> datetime:
    return datetime.now(timezone.utc)

def _row_to_dict(obj: Any) -> dict[str, Any] | None:
    if obj is None:
        return None
    # Convert SQLAlchemy model instance to dict
    res = {}
    for column in obj.__table__.columns:
        val = getattr(obj, column.name)
        if isinstance(val, datetime):
            res[column.name] = val.isoformat()
        else:
            res[column.name] = val
    return res

def _json(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(str(value))
    except Exception:
        return default

def init_module2_store(seed_entities: Iterable[dict[str, Any]] | None = None) -> None:
    if seed_entities:
        with get_session() as session:
            for entity in seed_entities:
                upsert_crm_entity(
                    kind=str(entity.get("kind") or "CLIENT"),
                    name=entity.get("name"),
                    email=entity.get("email"),
                    domain=entity.get("domain"),
                    status=entity.get("status", "ACTIVE"),
                    tier=entity.get("tier"),
                    notes=entity.get("notes"),
                    active=int(entity.get("active", 1)),
                    session=session,
                )

def list_crm_entities(kind: str | None = None, session: Session | None = None) -> list[dict[str, Any]]:
    close_session = session is None
    session = session or get_session()
    try:
        stmt = select(CrmEntity).order_by(desc(CrmEntity.updated_at), desc(CrmEntity.id))
        if kind:
            stmt = stmt.where(CrmEntity.kind == kind.upper())
        objs = session.execute(stmt).scalars().all()
        return [_row_to_dict(obj) for obj in objs]
    finally:
        if close_session:
            session.close()

def upsert_crm_entity(
    *,
    kind: str,
    name: str | None = None,
    email: str | None = None,
    domain: str | None = None,
    status: str = "ACTIVE",
    tier: str | None = None,
    notes: str | None = None,
    active: int = 1,
    session: Session | None = None,
) -> dict[str, Any]:
    kind = (kind or "CLIENT").upper().strip()
    email_value = (email or "").strip().lower() or None
    domain_value = (domain or "").strip().lower() or None
    
    close_session = session is None
    session = session or get_session()
    try:
        stmt = select(CrmEntity).where(CrmEntity.kind == kind)
        if email_value:
            stmt = stmt.where(CrmEntity.email == email_value)
        elif domain_value:
            stmt = stmt.where(CrmEntity.domain == domain_value)
        else:
            stmt = stmt.where(False) # No email or domain, won't match existing unique
            
        existing = session.execute(stmt).scalars().first() if (email_value or domain_value) else None
        
        if existing:
            if name is not None: existing.name = name
            if email_value is not None: existing.email = email_value
            if domain_value is not None: existing.domain = domain_value
            existing.status = status
            if tier is not None: existing.tier = tier
            if notes is not None: existing.notes = notes
            existing.active = bool(active)
            existing.updated_at = _now()
            obj = existing
        else:
            obj = CrmEntity(
                kind=kind,
                name=name,
                email=email_value,
                domain=domain_value,
                status=status,
                tier=tier,
                notes=notes,
                active=bool(active)
            )
            session.add(obj)
            
        session.commit()
        session.refresh(obj)
        return _row_to_dict(obj) or {}
    finally:
        if close_session:
            session.close()

def match_crm_entity(*, sender_email: str | None = None, sender_name: str | None = None, sender_domain: str | None = None, kinds: Iterable[str] | None = None, session: Session | None = None) -> dict[str, Any] | None:
    close_session = session is None
    session = session or get_session()
    try:
        allowed = [k.upper() for k in kinds] if kinds else None
        
        # 1. Check Module 3 tables (Client and Lead)
        from backend.app.core.models import Client, Lead
        
        if sender_email:
            email_lower = sender_email.strip().lower()
            if not allowed or "CLIENT" in allowed:
                client = session.query(Client).filter(Client.email == email_lower).first()
                if client:
                    return {"id": f"C-{client.id}", "kind": "CLIENT", "name": client.contact_name or client.company_name, "email": client.email}
            if not allowed or "LEAD" in allowed:
                lead = session.query(Lead).filter(Lead.email == email_lower).first()
                if lead:
                    # FR-3.3: reset stall clock whenever Module 2 sees an email from this lead
                    lead.last_activity_at = _now()
                    session.commit()
                    return {"id": f"L-{lead.id}", "kind": "LEAD", "name": lead.contact_name or lead.company_name, "email": lead.email}

        def choose(objs: list[CrmEntity]) -> dict[str, Any] | None:
            for obj in objs:
                if not allowed or obj.kind in allowed:
                    return _row_to_dict(obj)
            return None

        # 2. Check Module 2 legacy CrmEntity table (Vendor / Internal)
        if sender_email:
            objs = session.execute(select(CrmEntity).where(CrmEntity.email == sender_email.strip().lower()).order_by(desc(CrmEntity.updated_at), desc(CrmEntity.id))).scalars().all()
            match = choose(objs)
            if match: return match
        if sender_domain:
            objs = session.execute(select(CrmEntity).where(CrmEntity.domain == sender_domain.strip().lower()).order_by(desc(CrmEntity.updated_at), desc(CrmEntity.id))).scalars().all()
            match = choose(objs)
            if match: return match
        if sender_name:
            objs = session.execute(select(CrmEntity).where(func.lower(CrmEntity.name) == sender_name.strip().lower()).order_by(desc(CrmEntity.updated_at), desc(CrmEntity.id))).scalars().all()
            match = choose(objs)
            if match: return match
        return None
    finally:
        if close_session:
            session.close()

def list_email_accounts(session: Session | None = None) -> list[dict[str, Any]]:
    close_session = session is None
    session = session or get_session()
    try:
        objs = session.execute(select(EmailAccount).order_by(desc(EmailAccount.updated_at), desc(EmailAccount.id))).scalars().all()
        result = []
        for obj in objs:
            item = _row_to_dict(obj)
            item["message_count"] = session.scalar(select(func.count()).select_from(EmailMessage).where(EmailMessage.account_id == obj.id)) or 0
            item["needs_reply_count"] = session.scalar(select(func.count()).select_from(EmailMessage).where(EmailMessage.account_id == obj.id, EmailMessage.reply_needed == True)) or 0
            item["metadata"] = item.get("metadata_json", {})
            if "refresh_token" in item["metadata"] or "token" in item["metadata"]:
                item["connection_status"] = "CONNECTED"
            else:
                item["connection_status"] = "DISCONNECTED"
            result.append(item)
        return result
    finally:
        if close_session:
            session.close()

def get_email_account(account_id: int, session: Session | None = None) -> dict[str, Any] | None:
    close_session = session is None
    session = session or get_session()
    try:
        obj = session.get(EmailAccount, account_id)
        if obj is None:
            return None
        item = _row_to_dict(obj)
        item["metadata"] = item.get("metadata_json", {})
        return item
    finally:
        if close_session:
            session.close()

def get_email_account_by_address(email_address: str, session: Session | None = None) -> dict[str, Any] | None:
    close_session = session is None
    session = session or get_session()
    try:
        obj = session.execute(select(EmailAccount).where(EmailAccount.email_address == email_address.strip().lower())).scalars().first()
        if obj is None:
            return None
        item = _row_to_dict(obj)
        item["metadata"] = item.get("metadata_json", {})
        return item
    finally:
        if close_session:
            session.close()

def upsert_email_account(*, provider: str, email_address: str, display_name: str | None = None, active: int = 1, sync_enabled: int = 1, metadata: dict[str, Any] | None = None, session: Session | None = None) -> dict[str, Any]:
    provider_value = (provider or "gmail").strip().lower()
    email_value = email_address.strip().lower()
    
    close_session = session is None
    session = session or get_session()
    try:
        obj = session.execute(select(EmailAccount).where(EmailAccount.email_address == email_value)).scalars().first()
        if obj:
            obj.provider = provider_value
            if display_name is not None:
                obj.display_name = display_name
            obj.active = bool(active)
            obj.sync_enabled = bool(sync_enabled)
            obj.metadata_json = metadata or {}
        else:
            obj = EmailAccount(
                provider=provider_value,
                email_address=email_value,
                display_name=display_name,
                active=bool(active),
                sync_enabled=bool(sync_enabled),
                metadata_json=metadata or {}
            )
            session.add(obj)
        session.commit()
        return get_email_account_by_address(email_value, session=session) or {}
    finally:
        if close_session:
            session.close()

def update_email_account(account_id: int, **fields: Any) -> dict[str, Any] | None:
    allowed = {"provider", "display_name", "active", "sync_enabled", "last_sync_at", "sync_cursor", "metadata_json"}
    payload = {key: value for key, value in fields.items() if key in allowed and value is not None}
    if not payload:
        return get_email_account(account_id)
        
    with get_session() as session:
        obj = session.get(EmailAccount, account_id)
        if obj:
            for k, v in payload.items():
                if k == "provider": v = str(v).strip().lower()
                setattr(obj, k, v)
            session.commit()
        return get_email_account(account_id)

def delete_email_account(account_id: int) -> None:
    with get_session() as session:
        obj = session.get(EmailAccount, account_id)
        if obj:
            session.delete(obj)
            session.commit()

def delete_crm_entity(entity_id: int) -> None:
    with get_session() as session:
        obj = session.get(CrmEntity, entity_id)
        if obj:
            session.delete(obj)
            session.commit()

def get_crm_entity(entity_id: int, session: Session | None = None) -> dict[str, Any] | None:
    close_session = session is None
    session = session or get_session()
    try:
        obj = session.get(CrmEntity, entity_id)
        return _row_to_dict(obj)
    finally:
        if close_session:
            session.close()

def _message_lookup(session: Session, account_id: int, provider_message_id: str | None = None, message_hash: str | None = None) -> EmailMessage | None:
    if provider_message_id:
        obj = session.execute(select(EmailMessage).where(EmailMessage.account_id == account_id, EmailMessage.provider_message_id == provider_message_id)).scalars().first()
        if obj: return obj
    if message_hash:
        obj = session.execute(select(EmailMessage).where(EmailMessage.account_id == account_id, EmailMessage.message_hash == message_hash)).scalars().first()
        if obj: return obj
    return None

def _payload_hash(payload: dict[str, Any]) -> str:
    serial = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(serial.encode("utf-8")).hexdigest()

def get_email_message(message_id: int, session: Session | None = None) -> dict[str, Any] | None:
    close_session = session is None
    session = session or get_session()
    try:
        obj = session.get(EmailMessage, message_id)
        if not obj:
            return None
        item = _row_to_dict(obj)
        return item
    finally:
        if close_session:
            session.close()

def list_email_messages(*, account_id: int | None = None, category: str | None = None, status: str | None = None, needs_reply: bool | None = None, limit: int = 200, session: Session | None = None) -> list[dict[str, Any]]:
    close_session = session is None
    session = session or get_session()
    try:
        stmt = select(EmailMessage)
        if account_id is not None:
            stmt = stmt.where(EmailMessage.account_id == account_id)
        if category:
            stmt = stmt.where(EmailMessage.category == category.upper())
        if status:
            if ',' in status:
                stmt = stmt.where(EmailMessage.status.in_([s.strip().upper() for s in status.split(',')]))
            else:
                stmt = stmt.where(EmailMessage.status == status.upper())
        if needs_reply is not None:
            stmt = stmt.where(EmailMessage.reply_needed == needs_reply)
            
        stmt = stmt.order_by(desc(func.coalesce(EmailMessage.received_at, EmailMessage.created_at)), desc(EmailMessage.id)).limit(limit)
        objs = session.execute(stmt).scalars().all()
        
        result = []
        for obj in objs:
            item = _row_to_dict(obj)
            item["action_item_count"] = session.scalar(select(func.count()).select_from(EmailActionItem).where(EmailActionItem.message_id == obj.id)) or 0
            
            draft_obj = session.execute(select(EmailDraft).where(EmailDraft.message_id == obj.id).order_by(desc(EmailDraft.id)).limit(1)).scalars().first()
            if draft_obj:
                item["draft_id"] = draft_obj.id
                item["draft_subject"] = draft_obj.subject
                item["draft_snippet"] = draft_obj.body_text
                item["draft_count"] = 1
            else:
                item["draft_id"] = None
                item["draft_count"] = 0
                
            item["is_potential_lead"] = item.get("category") == "LEAD" and item.get("matched_entity_id") is None
                
            action_objs = session.execute(select(EmailActionItem).where(EmailActionItem.message_id == obj.id)).scalars().all()
            item["action_items"] = [{"id": a.id, "task_description": a.task, "status": a.status.lower() if a.status else 'pending'} for a in action_objs]
            
            result.append(item)
        return result
    finally:
        if close_session:
            session.close()

def upsert_email_message(account_id: int, payload: dict[str, Any], session: Session | None = None) -> dict[str, Any]:
    close_session = session is None
    session = session or get_session()
    try:
        provider_message_id = str(payload.get("provider_message_id") or payload.get("message_id") or payload.get("message_hash") or "").strip()
        if not provider_message_id:
            raise ValueError("provider_message_id is required")
        message_hash = str(payload.get("message_hash") or _payload_hash({**payload, "account_id": account_id}))
        
        existing = _message_lookup(session, account_id, provider_message_id=provider_message_id, message_hash=message_hash)
        
        raw_json = payload.get("raw_json")
        if isinstance(raw_json, str):
            raw_json = _json(raw_json, {})
        elif raw_json is None:
            raw_json = payload
            
        fields = {
            "thread_id": payload.get("thread_id"),
            "sender_email": payload.get("sender_email"),
            "sender_name": payload.get("sender_name"),
            "sender_domain": payload.get("sender_domain"),
            "subject": payload.get("subject"),
            "snippet": payload.get("snippet"),
            "body_text": payload.get("body_text"),
            "body_html": payload.get("body_html"),
            "received_at": payload.get("received_at"), # Needs to be parsed if string, but SQLAlchemy might handle ISO string
            "message_hash": message_hash,
            "raw_json": raw_json,
            "category": payload.get("category"),
            "subcategory": payload.get("subcategory"),
            "confidence": payload.get("confidence"),
            "matched_entity_id": payload.get("matched_entity_id"),
            "matched_entity_kind": payload.get("matched_entity_kind"),
            "reply_needed": bool(payload.get("reply_needed")) if "reply_needed" in payload else None,
            "status": str(payload.get("status") or "NEW").upper(),
            "ai_summary": payload.get("ai_summary"),
            "ai_notes": payload.get("ai_notes"),
            "ai_questions": payload.get("ai_questions") or [],
        }
        
        # Format dates if needed, though most systems pass ISO strings which might need conversion to datetime
        received_at = payload.get("received_at")
        if isinstance(received_at, str):
            try:
                fields["received_at"] = datetime.fromisoformat(received_at.replace("Z", "+00:00"))
            except Exception:
                pass

        if existing:
            for k, v in fields.items():
                setattr(existing, k, v)
            obj = existing
        else:
            obj = EmailMessage(
                account_id=account_id,
                provider_message_id=provider_message_id,
                **fields
            )
            session.add(obj)
            
        session.commit()
        session.refresh(obj)
        return get_email_message(obj.id, session=session) or {}
    finally:
        if close_session:
            session.close()

def set_email_action_items(message_id: int, items: Iterable[dict[str, Any]], session: Session | None = None) -> list[dict[str, Any]]:
    close_session = session is None
    session = session or get_session()
    try:
        session.execute(delete(EmailActionItem).where(EmailActionItem.message_id == message_id))
        
        created = []
        for item in items:
            action_text = str(item.get("task") or item.get("action") or item.get("text") or "").strip()
            if not action_text:
                continue
            priority = str(item.get("priority") or "medium").strip().lower()
            due_hint = item.get("due_hint") or item.get("due") or item.get("deadline")
            
            obj = EmailActionItem(
                message_id=message_id,
                task=action_text,
                priority=priority,
                due_hint=due_hint,
                status=str(item.get("status") or "OPEN").upper()
            )
            session.add(obj)
            created.append({"message_id": message_id, "action_text": action_text, "priority": priority, "due_hint": due_hint})
            
        session.commit()
        return created
    finally:
        if close_session:
            session.close()

def update_email_action_item(item_id: int, *, status: str | None = None, priority: str | None = None) -> dict[str, Any] | None:
    with get_session() as session:
        obj = session.get(EmailActionItem, item_id)
        if not obj:
            return None
        if status is not None:
            obj.status = status.upper()
        if priority is not None:
            obj.priority = priority.strip().lower()
        session.commit()
        session.refresh(obj)
        return _row_to_dict(obj)

def list_email_action_items(message_id: int | None = None, status: str | None = None, session: Session | None = None) -> list[dict[str, Any]]:
    close_session = session is None
    session = session or get_session()
    try:
        stmt = select(EmailActionItem, EmailMessage).outerjoin(EmailMessage, EmailMessage.id == EmailActionItem.message_id)
        if message_id is not None:
            stmt = stmt.where(EmailActionItem.message_id == message_id)
        if status:
            stmt = stmt.where(EmailActionItem.status == status.upper())
            
        stmt = stmt.order_by(desc(EmailActionItem.updated_at), desc(EmailActionItem.id))
        rows = session.execute(stmt).all()
        
        results = []
        for a_obj, m_obj in rows:
            item = _row_to_dict(a_obj)
            item["message_subject"] = m_obj.subject if m_obj else None
            item["sender_email"] = m_obj.sender_email if m_obj else None
            item["sender_name"] = m_obj.sender_name if m_obj else None
            results.append(item)
        return results
    finally:
        if close_session:
            session.close()

def update_email_message_status(message_id: int, status: str) -> dict[str, Any] | None:
    with get_session() as session:
        obj = session.get(EmailMessage, message_id)
        if obj:
            obj.status = status.upper()
            session.commit()
            return _row_to_dict(obj)
        return None

def upsert_email_draft(message_id: int, *, subject: str, body_text: str | None = None, body_html: str | None = None, provider: str = "gmail", provider_draft_id: str | None = None, status: str = "PENDING", session: Session | None = None) -> dict[str, Any]:
    close_session = session is None
    session = session or get_session()
    try:
        obj = session.execute(select(EmailDraft).where(EmailDraft.message_id == message_id)).scalars().first()
        if obj:
            obj.subject = subject
            obj.body_text = body_text
            obj.body_html = body_html
            obj.provider = provider
            obj.provider_draft_id = provider_draft_id
            obj.status = status.upper()
        else:
            obj = EmailDraft(
                message_id=message_id,
                subject=subject,
                body_text=body_text,
                body_html=body_html,
                provider=provider,
                provider_draft_id=provider_draft_id,
                status=status.upper()
            )
            session.add(obj)
        session.commit()
        session.refresh(obj)
        return _row_to_dict(obj) or {}
    finally:
        if close_session:
            session.close()

def get_email_draft(draft_id: int, session: Session | None = None) -> dict[str, Any] | None:
    close_session = session is None
    session = session or get_session()
    try:
        obj = session.get(EmailDraft, draft_id)
        return _row_to_dict(obj)
    finally:
        if close_session:
            session.close()

def update_email_draft(draft_id: int, **fields: Any) -> dict[str, Any] | None:
    allowed = {"subject", "body_text", "body_html", "provider_draft_id", "status"}
    payload = {key: value for key, value in fields.items() if key in allowed and value is not None}
    if not payload:
        return get_email_draft(draft_id)
        
    with get_session() as session:
        obj = session.get(EmailDraft, draft_id)
        if obj:
            for k, v in payload.items():
                if k == "status": v = str(v).upper()
                setattr(obj, k, v)
            session.commit()
        return get_email_draft(draft_id)

def list_email_drafts(*, account_id: int | None = None, status: str | None = None, limit: int = 200, session: Session | None = None) -> list[dict[str, Any]]:
    close_session = session is None
    session = session or get_session()
    try:
        stmt = select(EmailDraft, EmailMessage).join(EmailMessage, EmailMessage.id == EmailDraft.message_id)
        if account_id is not None:
            stmt = stmt.where(EmailMessage.account_id == account_id)
        if status:
            stmt = stmt.where(EmailDraft.status == status.upper())
            
        stmt = stmt.order_by(desc(EmailDraft.updated_at), desc(EmailDraft.id)).limit(limit)
        rows = session.execute(stmt).all()
        
        results = []
        for d_obj, m_obj in rows:
            item = _row_to_dict(d_obj)
            item["message_subject"] = m_obj.subject if m_obj else None
            item["sender_email"] = m_obj.sender_email if m_obj else None
            item["sender_name"] = m_obj.sender_name if m_obj else None
            item["category"] = m_obj.category if m_obj else None
            item["reply_needed"] = bool(m_obj.reply_needed) if m_obj else False
            item["ai_questions"] = m_obj.ai_questions if m_obj else []
            results.append(item)
        return results
    finally:
        if close_session:
            session.close()

def create_email_triage_run(account_id: int | None = None, *, run_id: str | None = None, message: str | None = None, session: Session | None = None) -> dict[str, Any]:
    close_session = session is None
    session = session or get_session()
    try:
        obj = EmailTriageRun(
            account_id=account_id,
            status="running",
            message=message
        )
        session.add(obj)
        session.commit()
        session.refresh(obj)
        return get_email_triage_run(obj.id, session=session) or {}
    finally:
        if close_session:
            session.close()

def update_email_triage_run(run_id: int, **fields: Any) -> dict[str, Any] | None:
    allowed = {"status", "finished_at", "scanned_count", "classified_count", "drafted_count", "error", "message"}
    payload = {key: value for key, value in fields.items() if key in allowed and value is not None}
    if not payload:
        return get_email_triage_run(run_id)
        
    with get_session() as session:
        obj = session.get(EmailTriageRun, run_id)
        if obj:
            for k, v in payload.items():
                if k == "finished_at" and isinstance(v, str):
                    try:
                        v = datetime.fromisoformat(v.replace("Z", "+00:00"))
                    except Exception:
                        pass
                setattr(obj, k, v)
            session.commit()
        return get_email_triage_run(run_id)

def get_email_triage_run(run_id: int, session: Session | None = None) -> dict[str, Any] | None:
    close_session = session is None
    session = session or get_session()
    try:
        obj = session.get(EmailTriageRun, run_id)
        return _row_to_dict(obj)
    finally:
        if close_session:
            session.close()

def list_email_triage_runs(account_id: int | None = None, limit: int = 50, session: Session | None = None) -> list[dict[str, Any]]:
    close_session = session is None
    session = session or get_session()
    try:
        stmt = select(EmailTriageRun)
        if account_id:
            stmt = stmt.where(EmailTriageRun.account_id == account_id)
        stmt = stmt.order_by(desc(EmailTriageRun.started_at)).limit(limit)
        objs = session.execute(stmt).scalars().all()
        return [_row_to_dict(obj) for obj in objs]
    finally:
        if close_session:
            session.close()

def is_email_processed(gmail_message_id: str, session: Session | None = None) -> bool:
    close_session = session is None
    session = session or get_session()
    try:
        obj = session.get(EmailProcessed, gmail_message_id)
        return obj is not None
    finally:
        if close_session:
            session.close()

def mark_email_processed(gmail_message_id: str, account_id: int, session: Session | None = None) -> None:
    close_session = session is None
    session = session or get_session()
    try:
        obj = session.get(EmailProcessed, gmail_message_id)
        if not obj:
            obj = EmailProcessed(
                provider_message_id=gmail_message_id,
                account_id=account_id
            )
            session.add(obj)
            session.commit()
    except IntegrityError:
        session.rollback()
    finally:
        if close_session:
            session.close()

def check_and_increment_daily_llm_usage(limit: int = 900, session: Session | None = None) -> bool:
    close_session = session is None
    session = session or get_session()
    try:
        today_str = datetime.now(timezone.utc).strftime('%Y-%m-%d')
        obj = session.get(LlmDailyUsage, today_str)
        
        if obj:
            if obj.calls_made >= limit:
                return False
            obj.calls_made += 1
        else:
            obj = LlmDailyUsage(date_key=today_str, calls_made=1)
            session.add(obj)
            
        session.commit()
        return True
    finally:
        if close_session:
            session.close()

def get_email_overview(session: Session | None = None) -> dict[str, Any]:
    close_session = session is None
    session = session or get_session()
    try:
        overview: dict[str, Any] = {
            "accounts": session.scalar(select(func.count()).select_from(EmailAccount)) or 0,
            "messages": session.scalar(select(func.count()).select_from(EmailMessage)) or 0,
            "needs_reply": session.scalar(select(func.count()).select_from(EmailMessage).where(EmailMessage.reply_needed == True, EmailMessage.status != 'REPLIED')) or 0,
            "drafts": session.scalar(select(func.count()).select_from(EmailDraft).where(EmailDraft.status.not_in(['SENT', 'REJECTED']))) or 0,
            "open_action_items": session.scalar(select(func.count()).select_from(EmailActionItem).where(EmailActionItem.status == 'OPEN')) or 0,
        }
        
        categories_result = session.execute(
            select(func.coalesce(EmailMessage.category, 'UNCLASSIFIED').label('category'), func.count().label('count'))
            .group_by(func.coalesce(EmailMessage.category, 'UNCLASSIFIED'))
            .order_by(desc('count'))
        ).all()
        
        overview["categories"] = [{"category": row.category, "count": int(row.count)} for row in categories_result]
        
        latest_run = session.execute(select(EmailTriageRun).order_by(desc(EmailTriageRun.started_at)).limit(1)).scalars().first()
        overview["latest_run"] = _row_to_dict(latest_run) if latest_run else None
        
        return overview
    finally:
        if close_session:
            session.close()
