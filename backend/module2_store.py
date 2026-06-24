from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from backend.settings import settings

DB_PATH = Path(settings.db_path)
_LOCK = threading.RLock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=30000;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def _json(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(str(value))
    except Exception:
        return default


def _schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS crm_entities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            name TEXT,
            email TEXT,
            domain TEXT,
            status TEXT NOT NULL DEFAULT 'ACTIVE',
            tier TEXT,
            notes TEXT,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(kind, email),
            UNIQUE(kind, domain)
        );

        CREATE TABLE IF NOT EXISTS email_accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            provider TEXT NOT NULL DEFAULT 'gmail',
            email_address TEXT NOT NULL UNIQUE,
            display_name TEXT,
            active INTEGER NOT NULL DEFAULT 1,
            sync_enabled INTEGER NOT NULL DEFAULT 1,
            last_sync_at TEXT,
            sync_cursor TEXT,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS email_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id INTEGER NOT NULL,
            provider_message_id TEXT NOT NULL,
            thread_id TEXT,
            sender_email TEXT,
            sender_name TEXT,
            sender_domain TEXT,
            subject TEXT,
            snippet TEXT,
            body_text TEXT,
            body_html TEXT,
            received_at TEXT,
            message_hash TEXT NOT NULL,
            raw_json TEXT NOT NULL DEFAULT '{}',
            category TEXT,
            subcategory TEXT,
            confidence REAL,
            matched_entity_id INTEGER,
            reply_needed INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'NEW',
            ai_summary TEXT,
            ai_notes TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(account_id, provider_message_id),
            UNIQUE(account_id, message_hash),
            FOREIGN KEY(account_id) REFERENCES email_accounts(id) ON DELETE CASCADE,
            FOREIGN KEY(matched_entity_id) REFERENCES crm_entities(id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS email_action_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            message_id INTEGER NOT NULL,
            action_text TEXT NOT NULL,
            priority TEXT NOT NULL DEFAULT 'medium',
            due_hint TEXT,
            status TEXT NOT NULL DEFAULT 'OPEN',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(message_id) REFERENCES email_messages(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS email_drafts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            message_id INTEGER NOT NULL UNIQUE,
            subject TEXT NOT NULL,
            body_text TEXT NOT NULL,
            body_html TEXT,
            provider TEXT NOT NULL DEFAULT 'gmail',
            provider_draft_id TEXT,
            status TEXT NOT NULL DEFAULT 'PENDING',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(message_id) REFERENCES email_messages(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS email_triage_runs (
            id TEXT PRIMARY KEY,
            account_id INTEGER,
            status TEXT NOT NULL,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            scanned_count INTEGER NOT NULL DEFAULT 0,
            classified_count INTEGER NOT NULL DEFAULT 0,
            drafted_count INTEGER NOT NULL DEFAULT 0,
            error TEXT,
            message TEXT,
            FOREIGN KEY(account_id) REFERENCES email_accounts(id) ON DELETE SET NULL
        );

        CREATE INDEX IF NOT EXISTS idx_email_messages_account_received ON email_messages(account_id, received_at DESC);
        CREATE INDEX IF NOT EXISTS idx_email_messages_category ON email_messages(category);
        CREATE INDEX IF NOT EXISTS idx_email_messages_reply ON email_messages(reply_needed, status);
        CREATE INDEX IF NOT EXISTS idx_email_action_items_status ON email_action_items(status);
        CREATE INDEX IF NOT EXISTS idx_email_triage_runs_account ON email_triage_runs(account_id, started_at DESC);
        """
    )


def init_module2_store(seed_entities: Iterable[dict[str, Any]] | None = None) -> None:
    with _LOCK:
        conn = _connect()
        try:
            _schema(conn)
            if seed_entities:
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
                        conn=conn,
                    )
            conn.commit()
        finally:
            conn.close()

def list_crm_entities(kind: str | None = None, conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    close_conn = conn is None
    conn = conn or _connect()
    try:
        if kind:
            rows = conn.execute("SELECT * FROM crm_entities WHERE kind = ? ORDER BY updated_at DESC, id DESC", (kind.upper(),)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM crm_entities ORDER BY updated_at DESC, id DESC").fetchall()
        return [dict(row) for row in rows]
    finally:
        if close_conn:
            conn.close()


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
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    kind = (kind or "CLIENT").upper().strip()
    email_value = (email or "").strip().lower() or None
    domain_value = (domain or "").strip().lower() or None
    with _LOCK:
        close_conn = conn is None
        conn = conn or _connect()
        try:
            now = _now()
            existing = None
            if email_value:
                existing = conn.execute("SELECT * FROM crm_entities WHERE kind = ? AND email = ?", (kind, email_value)).fetchone()
            if existing is None and domain_value:
                existing = conn.execute("SELECT * FROM crm_entities WHERE kind = ? AND domain = ?", (kind, domain_value)).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE crm_entities
                    SET name = COALESCE(?, name),
                        email = COALESCE(?, email),
                        domain = COALESCE(?, domain),
                        status = ?,
                        tier = COALESCE(?, tier),
                        notes = COALESCE(?, notes),
                        active = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (name, email_value, domain_value, status, tier, notes, int(active), now, existing["id"]),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO crm_entities (kind, name, email, domain, status, tier, notes, active, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (kind, name, email_value, domain_value, status, tier, notes, int(active), now, now),
                )
            conn.commit()
            if email_value:
                row = conn.execute("SELECT * FROM crm_entities WHERE kind = ? AND email = ?", (kind, email_value)).fetchone()
            elif domain_value:
                row = conn.execute("SELECT * FROM crm_entities WHERE kind = ? AND domain = ?", (kind, domain_value)).fetchone()
            else:
                row = conn.execute("SELECT * FROM crm_entities WHERE kind = ? ORDER BY updated_at DESC, id DESC LIMIT 1", (kind,)).fetchone()
            return dict(row) if row else {}
        finally:
            if close_conn:
                conn.close()


def match_crm_entity(*, sender_email: str | None = None, sender_name: str | None = None, sender_domain: str | None = None, kinds: Iterable[str] | None = None, conn: sqlite3.Connection | None = None) -> dict[str, Any] | None:
    close_conn = conn is None
    conn = conn or _connect()
    try:
        allowed = [kind.upper() for kind in kinds] if kinds else None

        def choose(rows: list[sqlite3.Row]) -> dict[str, Any] | None:
            for row in rows:
                entity = dict(row)
                if not allowed or entity["kind"] in allowed:
                    return entity
            return None

        if sender_email:
            match = choose(conn.execute("SELECT * FROM crm_entities WHERE email = ? ORDER BY updated_at DESC, id DESC", (sender_email.strip().lower(),)).fetchall())
            if match:
                return match
        if sender_domain:
            match = choose(conn.execute("SELECT * FROM crm_entities WHERE domain = ? ORDER BY updated_at DESC, id DESC", (sender_domain.strip().lower(),)).fetchall())
            if match:
                return match
        if sender_name:
            match = choose(conn.execute("SELECT * FROM crm_entities WHERE LOWER(name) = ? ORDER BY updated_at DESC, id DESC", (sender_name.strip().lower(),)).fetchall())
            if match:
                return match
        return None
    finally:
        if close_conn:
            conn.close()


def list_email_accounts(conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    close_conn = conn is None
    conn = conn or _connect()
    try:
        rows = conn.execute(
            """
            SELECT a.*,
                   COALESCE((SELECT COUNT(*) FROM email_messages m WHERE m.account_id = a.id), 0) AS message_count,
                   COALESCE((SELECT COUNT(*) FROM email_messages m WHERE m.account_id = a.id AND m.reply_needed = 1), 0) AS needs_reply_count
            FROM email_accounts a
            ORDER BY a.updated_at DESC, a.id DESC
            """
        ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["active"] = bool(item.get("active"))
            item["sync_enabled"] = bool(item.get("sync_enabled"))
            item["message_count"] = int(item.get("message_count") or 0)
            item["needs_reply_count"] = int(item.get("needs_reply_count") or 0)
            item["metadata"] = _json(item.get("metadata_json"), {})
            result.append(item)
        return result
    finally:
        if close_conn:
            conn.close()


def get_email_account(account_id: int, conn: sqlite3.Connection | None = None) -> dict[str, Any] | None:
    close_conn = conn is None
    conn = conn or _connect()
    try:
        row = conn.execute("SELECT * FROM email_accounts WHERE id = ?", (account_id,)).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["active"] = bool(item.get("active"))
        item["sync_enabled"] = bool(item.get("sync_enabled"))
        item["metadata"] = _json(item.get("metadata_json"), {})
        return item
    finally:
        if close_conn:
            conn.close()


def upsert_email_account(*, provider: str, email_address: str, display_name: str | None = None, active: int = 1, sync_enabled: int = 1, metadata: dict[str, Any] | None = None, conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    provider_value = (provider or "gmail").strip().lower()
    email_value = email_address.strip().lower()
    metadata_json = json.dumps(metadata or {}, ensure_ascii=False)
    with _LOCK:
        close_conn = conn is None
        conn = conn or _connect()
        try:
            now = _now()
            existing = conn.execute("SELECT * FROM email_accounts WHERE email_address = ?", (email_value,)).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE email_accounts
                    SET provider = ?, display_name = COALESCE(?, display_name), active = ?, sync_enabled = ?, metadata_json = ?, updated_at = ?
                    WHERE email_address = ?
                    """,
                    (provider_value, display_name, int(active), int(sync_enabled), metadata_json, now, email_value),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO email_accounts (provider, email_address, display_name, active, sync_enabled, metadata_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (provider_value, email_value, display_name, int(active), int(sync_enabled), metadata_json, now, now),
                )
            conn.commit()
            return get_email_account_by_address(email_value, conn=conn) or {}
        finally:
            if close_conn:
                conn.close()


def get_email_account_by_address(email_address: str, conn: sqlite3.Connection | None = None) -> dict[str, Any] | None:
    close_conn = conn is None
    conn = conn or _connect()
    try:
        row = conn.execute("SELECT * FROM email_accounts WHERE email_address = ?", (email_address.strip().lower(),)).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["active"] = bool(item.get("active"))
        item["sync_enabled"] = bool(item.get("sync_enabled"))
        item["metadata"] = _json(item.get("metadata_json"), {})
        return item
    finally:
        if close_conn:
            conn.close()


def update_email_account(account_id: int, **fields: Any) -> dict[str, Any] | None:
    allowed = {"provider", "display_name", "active", "sync_enabled", "last_sync_at", "sync_cursor", "metadata_json"}
    payload = {key: value for key, value in fields.items() if key in allowed and value is not None}
    if not payload:
        return get_email_account(account_id)
    with _LOCK:
        conn = _connect()
        try:
            now = _now()
            if "provider" in payload:
                payload["provider"] = str(payload["provider"]).strip().lower()
            if "metadata_json" in payload and not isinstance(payload["metadata_json"], str):
                payload["metadata_json"] = json.dumps(payload["metadata_json"], ensure_ascii=False)
            assignments = ", ".join(f"{key} = ?" for key in payload)
            conn.execute(f"UPDATE email_accounts SET {assignments}, updated_at = ? WHERE id = ?", (*payload.values(), now, account_id))
            conn.commit()
            return get_email_account(account_id, conn=conn)
        finally:
            conn.close()


def delete_email_account(account_id: int) -> None:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("DELETE FROM email_accounts WHERE id = ?", (account_id,))
            conn.commit()
        finally:
            conn.close()

def _message_lookup(conn: sqlite3.Connection, account_id: int, provider_message_id: str | None = None, message_hash: str | None = None) -> sqlite3.Row | None:
    if provider_message_id:
        row = conn.execute("SELECT * FROM email_messages WHERE account_id = ? AND provider_message_id = ?", (account_id, provider_message_id)).fetchone()
        if row:
            return row
    if message_hash:
        row = conn.execute("SELECT * FROM email_messages WHERE account_id = ? AND message_hash = ?", (account_id, message_hash)).fetchone()
        if row:
            return row
    return None


def _payload_hash(payload: dict[str, Any]) -> str:
    serial = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(serial.encode("utf-8")).hexdigest()


def get_email_message(message_id: int, conn: sqlite3.Connection | None = None) -> dict[str, Any] | None:
    close_conn = conn is None
    conn = conn or _connect()
    try:
        row = conn.execute("SELECT * FROM email_messages WHERE id = ?", (message_id,)).fetchone()
        return dict(row) if row else None
    finally:
        if close_conn:
            conn.close()


def list_email_messages(*, account_id: int | None = None, category: str | None = None, status: str | None = None, needs_reply: bool | None = None, limit: int = 200, conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    close_conn = conn is None
    conn = conn or _connect()
    try:
        clauses = ["1 = 1"]
        params: list[Any] = []
        if account_id is not None:
            clauses.append("account_id = ?")
            params.append(account_id)
        if category:
            clauses.append("category = ?")
            params.append(category.upper())
        if status:
            clauses.append("status = ?")
            params.append(status.upper())
        if needs_reply is not None:
            clauses.append("reply_needed = ?")
            params.append(1 if needs_reply else 0)
        rows = conn.execute(
            f"""
            SELECT m.*,
                   COALESCE((SELECT COUNT(*) FROM email_action_items a WHERE a.message_id = m.id), 0) AS action_item_count,
                   COALESCE((SELECT COUNT(*) FROM email_drafts d WHERE d.message_id = m.id), 0) AS draft_count
            FROM email_messages m
            WHERE {' AND '.join(clauses)}
            ORDER BY datetime(COALESCE(received_at, created_at)) DESC, id DESC
            LIMIT ?
            """,
            (*params, limit),
        ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["reply_needed"] = bool(item.get("reply_needed"))
            item["raw_json"] = _json(item.get("raw_json"), {})
            item["action_item_count"] = int(item.get("action_item_count") or 0)
            item["draft_count"] = int(item.get("draft_count") or 0)
            result.append(item)
        return result
    finally:
        if close_conn:
            conn.close()


def upsert_email_message(account_id: int, payload: dict[str, Any], conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    with _LOCK:
        close_conn = conn is None
        conn = conn or _connect()
        try:
            now = _now()
            provider_message_id = str(payload.get("provider_message_id") or payload.get("message_id") or payload.get("message_hash") or "").strip()
            if not provider_message_id:
                raise ValueError("provider_message_id is required")
            message_hash = str(payload.get("message_hash") or _payload_hash({**payload, "account_id": account_id}))
            existing = _message_lookup(conn, account_id, provider_message_id=provider_message_id, message_hash=message_hash)
            raw_json = payload.get("raw_json")
            if not isinstance(raw_json, str):
                raw_json = json.dumps(raw_json if raw_json is not None else payload, ensure_ascii=False, default=str)
            values = (
                payload.get("thread_id"),
                payload.get("sender_email"),
                payload.get("sender_name"),
                payload.get("sender_domain"),
                payload.get("subject"),
                payload.get("snippet"),
                payload.get("body_text"),
                payload.get("body_html"),
                payload.get("received_at"),
                message_hash,
                raw_json,
                payload.get("category"),
                payload.get("subcategory"),
                payload.get("confidence"),
                payload.get("matched_entity_id"),
                int(bool(payload.get("reply_needed"))),
                str(payload.get("status") or "NEW").upper(),
                payload.get("ai_summary"),
                payload.get("ai_notes"),
            )
            if existing:
                conn.execute(
                    """
                    UPDATE email_messages
                    SET thread_id = ?, sender_email = ?, sender_name = ?, sender_domain = ?, subject = ?, snippet = ?,
                        body_text = ?, body_html = ?, received_at = ?, message_hash = ?, raw_json = ?, category = ?,
                        subcategory = ?, confidence = ?, matched_entity_id = ?, reply_needed = ?, status = ?,
                        ai_summary = ?, ai_notes = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (*values, now, existing["id"]),
                )
                message_id = existing["id"]
            else:
                conn.execute(
                    """
                    INSERT INTO email_messages (
                        account_id, provider_message_id, thread_id, sender_email, sender_name, sender_domain,
                        subject, snippet, body_text, body_html, received_at, message_hash, raw_json,
                        category, subcategory, confidence, matched_entity_id, reply_needed, status,
                        ai_summary, ai_notes, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (account_id, provider_message_id, *values, now, now),
                )
                message_id = conn.execute("SELECT id FROM email_messages WHERE account_id = ? AND provider_message_id = ?", (account_id, provider_message_id)).fetchone()[0]
            conn.commit()
            return get_email_message(message_id, conn=conn) or {}
        finally:
            if close_conn:
                conn.close()


def set_email_action_items(message_id: int, items: Iterable[dict[str, Any]], conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        close_conn = conn is None
        conn = conn or _connect()
        try:
            conn.execute("DELETE FROM email_action_items WHERE message_id = ?", (message_id,))
            created: list[dict[str, Any]] = []
            now = _now()
            for item in items:
                action_text = str(item.get("task") or item.get("action") or item.get("text") or "").strip()
                if not action_text:
                    continue
                priority = str(item.get("priority") or "medium").strip().lower()
                due_hint = item.get("due_hint") or item.get("due") or item.get("deadline")
                conn.execute(
                    """
                    INSERT INTO email_action_items (message_id, action_text, priority, due_hint, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (message_id, action_text, priority, due_hint, str(item.get("status") or "OPEN").upper(), now, now),
                )
                created.append({"message_id": message_id, "action_text": action_text, "priority": priority, "due_hint": due_hint})
            conn.commit()
            return created
        finally:
            if close_conn:
                conn.close()


def list_email_action_items(message_id: int | None = None, status: str | None = None, conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    close_conn = conn is None
    conn = conn or _connect()
    try:
        clauses = ["1 = 1"]
        params: list[Any] = []
        if message_id is not None:
            clauses.append("a.message_id = ?")
            params.append(message_id)
        if status:
            clauses.append("a.status = ?")
            params.append(status.upper())
        rows = conn.execute(
            f"""
            SELECT a.*, m.subject AS message_subject, m.sender_email, m.sender_name
            FROM email_action_items a
            LEFT JOIN email_messages m ON m.id = a.message_id
            WHERE {' AND '.join(clauses)}
            ORDER BY a.updated_at DESC, a.id DESC
            """,
            tuple(params),
        ).fetchall()
        return [dict(row) | {"message_subject": row["message_subject"], "sender_email": row["sender_email"], "sender_name": row["sender_name"]} for row in rows]
    finally:
        if close_conn:
            conn.close()


def upsert_email_draft(message_id: int, *, subject: str, body_text: str, body_html: str | None = None, provider: str = "gmail", provider_draft_id: str | None = None, status: str = "PENDING", conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    with _LOCK:
        close_conn = conn is None
        conn = conn or _connect()
        try:
            now = _now()
            existing = conn.execute("SELECT * FROM email_drafts WHERE message_id = ?", (message_id,)).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE email_drafts
                    SET subject = ?, body_text = ?, body_html = ?, provider = ?, provider_draft_id = ?, status = ?, updated_at = ?
                    WHERE message_id = ?
                    """,
                    (subject, body_text, body_html, provider, provider_draft_id, status.upper(), now, message_id),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO email_drafts (message_id, subject, body_text, body_html, provider, provider_draft_id, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (message_id, subject, body_text, body_html, provider, provider_draft_id, status.upper(), now, now),
                )
            conn.commit()
            row = conn.execute("SELECT * FROM email_drafts WHERE message_id = ?", (message_id,)).fetchone()
            return dict(row) if row else {}
        finally:
            if close_conn:
                conn.close()


def list_email_drafts(*, account_id: int | None = None, status: str | None = None, limit: int = 200, conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    close_conn = conn is None
    conn = conn or _connect()
    try:
        clauses = ["1 = 1"]
        params: list[Any] = []
        if account_id is not None:
            clauses.append("m.account_id = ?")
            params.append(account_id)
        if status:
            clauses.append("d.status = ?")
            params.append(status.upper())
        rows = conn.execute(
            f"""
            SELECT d.*, m.subject AS message_subject, m.sender_email, m.sender_name, m.category, m.reply_needed
            FROM email_drafts d
            JOIN email_messages m ON m.id = d.message_id
            WHERE {' AND '.join(clauses)}
            ORDER BY d.updated_at DESC, d.id DESC
            LIMIT ?
            """,
            (*params, limit),
        ).fetchall()
        return [dict(row) | {"message_subject": row["message_subject"], "sender_email": row["sender_email"], "sender_name": row["sender_name"], "category": row["category"], "reply_needed": bool(row["reply_needed"])} for row in rows]
    finally:
        if close_conn:
            conn.close()

def create_email_triage_run(account_id: int | None = None, *, run_id: str | None = None, message: str | None = None, conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    with _LOCK:
        close_conn = conn is None
        conn = conn or _connect()
        try:
            now = _now()
            run_id_value = run_id or hashlib.sha256(f"email:{account_id}:{now}".encode("utf-8")).hexdigest()[:24]
            conn.execute(
                "INSERT INTO email_triage_runs (id, account_id, status, started_at, message) VALUES (?, ?, ?, ?, ?)",
                (run_id_value, account_id, "running", now, message),
            )
            conn.commit()
            return get_email_triage_run(run_id_value, conn=conn) or {}
        finally:
            if close_conn:
                conn.close()


def update_email_triage_run(run_id: str, **fields: Any) -> dict[str, Any] | None:
    allowed = {"status", "finished_at", "scanned_count", "classified_count", "drafted_count", "error", "message"}
    payload = {key: value for key, value in fields.items() if key in allowed and value is not None}
    if not payload:
        return get_email_triage_run(run_id)
    with _LOCK:
        conn = _connect()
        try:
            assignments = ", ".join(f"{key} = ?" for key in payload)
            conn.execute(f"UPDATE email_triage_runs SET {assignments} WHERE id = ?", (*payload.values(), run_id))
            conn.commit()
            return get_email_triage_run(run_id, conn=conn)
        finally:
            conn.close()


def get_email_triage_run(run_id: str, conn: sqlite3.Connection | None = None) -> dict[str, Any] | None:
    close_conn = conn is None
    conn = conn or _connect()
    try:
        row = conn.execute("SELECT * FROM email_triage_runs WHERE id = ?", (run_id,)).fetchone()
        return dict(row) if row else None
    finally:
        if close_conn:
            conn.close()


def list_email_triage_runs(limit: int = 20, account_id: int | None = None, conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    close_conn = conn is None
    conn = conn or _connect()
    try:
        if account_id is None:
            rows = conn.execute("SELECT * FROM email_triage_runs ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM email_triage_runs WHERE account_id = ? ORDER BY started_at DESC LIMIT ?", (account_id, limit)).fetchall()
        return [dict(row) for row in rows]
    finally:
        if close_conn:
            conn.close()


def get_email_overview(conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    close_conn = conn is None
    conn = conn or _connect()
    try:
        overview: dict[str, Any] = {
            "accounts": int(conn.execute("SELECT COUNT(*) AS count FROM email_accounts").fetchone()["count"]),
            "messages": int(conn.execute("SELECT COUNT(*) AS count FROM email_messages").fetchone()["count"]),
            "needs_reply": int(conn.execute("SELECT COUNT(*) AS count FROM email_messages WHERE reply_needed = 1").fetchone()["count"]),
            "drafts": int(conn.execute("SELECT COUNT(*) AS count FROM email_drafts").fetchone()["count"]),
            "open_action_items": int(conn.execute("SELECT COUNT(*) AS count FROM email_action_items WHERE status = 'OPEN'").fetchone()["count"]),
        }
        categories = conn.execute(
            "SELECT COALESCE(category, 'UNCLASSIFIED') AS category, COUNT(*) AS count FROM email_messages GROUP BY COALESCE(category, 'UNCLASSIFIED') ORDER BY count DESC"
        ).fetchall()
        overview["categories"] = [{"category": row["category"], "count": int(row["count"])} for row in categories]
        latest_run = conn.execute("SELECT * FROM email_triage_runs ORDER BY started_at DESC LIMIT 1").fetchone()
        overview["latest_run"] = dict(latest_run) if latest_run else None
        return overview
    finally:
        if close_conn:
            conn.close()
