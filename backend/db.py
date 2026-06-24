from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from backend.settings import settings

DB_PATH = Path(settings.db_path)
_LOCK = threading.RLock()


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=30000;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


def _init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS assets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            url TEXT NOT NULL UNIQUE,
            active INTEGER NOT NULL DEFAULT 1,
            monitor_enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            last_run_at TEXT,
            last_status TEXT,
            last_message TEXT,
            last_product_count INTEGER NOT NULL DEFAULT 0,
            last_changed_count INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY,
            asset_id INTEGER,
            kind TEXT NOT NULL,
            status TEXT NOT NULL,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            message TEXT,
            discovered_count INTEGER NOT NULL DEFAULT 0,
            extracted_count INTEGER NOT NULL DEFAULT 0,
            changed_count INTEGER NOT NULL DEFAULT 0,
            error TEXT,
            FOREIGN KEY(asset_id) REFERENCES assets(id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_id INTEGER NOT NULL,
            product_url TEXT NOT NULL,
            product_name TEXT,
            description TEXT,
            price REAL,
            original_price REAL,
            discounted_price REAL,
            discount_percent REAL,
            has_discount INTEGER NOT NULL DEFAULT 0,
            stock_status TEXT,
            image_urls_json TEXT NOT NULL DEFAULT '[]',
            source_model TEXT,
            confidence_flag INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'SUCCESS',
            last_checked_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(asset_id, product_url),
            FOREIGN KEY(asset_id) REFERENCES assets(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS product_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL,
            asset_id INTEGER NOT NULL,
            snapshot_at TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            FOREIGN KEY(product_id) REFERENCES products(id) ON DELETE CASCADE,
            FOREIGN KEY(asset_id) REFERENCES assets(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS usage_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            asset_id INTEGER,
            product_url TEXT,
            kind TEXT NOT NULL DEFAULT 'extract'
        );
        """
    )


def init_db(seed_assets: Iterable[dict[str, Any]] | None = None) -> None:
    with _LOCK:
        conn = _connect()
        try:
            _init_schema(conn)
            if seed_assets:
                for asset in seed_assets:
                    upsert_asset(
                        asset.get("url", ""),
                        name=asset.get("name"),
                        active=int(asset.get("active", 1)),
                        monitor_enabled=int(asset.get("monitor_enabled", 1)),
                        conn=conn,
                    )
            conn.commit()
        finally:
            conn.close()


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return dict(row)


def list_assets(conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    close_conn = conn is None
    conn = conn or _connect()
    try:
        rows = conn.execute("SELECT * FROM assets ORDER BY id DESC").fetchall()
        return [dict(row) for row in rows]
    finally:
        if close_conn:
            conn.close()


def get_asset(asset_id: int, conn: sqlite3.Connection | None = None) -> dict[str, Any] | None:
    close_conn = conn is None
    conn = conn or _connect()
    try:
        row = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
        return _row_to_dict(row)
    finally:
        if close_conn:
            conn.close()


def get_asset_by_url(url: str, conn: sqlite3.Connection | None = None) -> dict[str, Any] | None:
    close_conn = conn is None
    conn = conn or _connect()
    try:
        row = conn.execute("SELECT * FROM assets WHERE url = ?", (url,)).fetchone()
        return _row_to_dict(row)
    finally:
        if close_conn:
            conn.close()


def upsert_asset(
    url: str,
    *,
    name: str | None = None,
    active: int = 1,
    monitor_enabled: int = 1,
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    if not url:
        raise ValueError("Asset URL is required")
    with _LOCK:
        close_conn = conn is None
        conn = conn or _connect()
        try:
            now = _utcnow()
            existing = conn.execute("SELECT * FROM assets WHERE url = ?", (url,)).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE assets
                    SET name = COALESCE(?, name),
                        active = ?,
                        monitor_enabled = ?,
                        updated_at = ?
                    WHERE url = ?
                    """,
                    (name, int(active), int(monitor_enabled), now, url),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO assets (name, url, active, monitor_enabled, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (name or _asset_name_from_url(url), url, int(active), int(monitor_enabled), now, now),
                )
            conn.commit()
            return get_asset_by_url(url, conn=conn) or {}
        finally:
            if close_conn:
                conn.close()


def update_asset(asset_id: int, **fields: Any) -> dict[str, Any] | None:
    allowed = {"name", "active", "monitor_enabled", "last_run_at", "last_status", "last_message", "last_product_count", "last_changed_count"}
    payload = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not payload:
        return get_asset(asset_id)
    with _LOCK:
        conn = _connect()
        try:
            now = _utcnow()
            assignments = ", ".join(f"{key} = ?" for key in payload)
            values = list(payload.values()) + [now, asset_id]
            conn.execute(f"UPDATE assets SET {assignments}, updated_at = ? WHERE id = ?", values)
            conn.commit()
            return get_asset(asset_id, conn=conn)
        finally:
            conn.close()


def delete_asset(asset_id: int) -> None:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
            conn.commit()
        finally:
            conn.close()


def list_products(asset_id: int | None = None, conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    close_conn = conn is None
    conn = conn or _connect()
    try:
        if asset_id is None:
            rows = conn.execute("SELECT * FROM products ORDER BY updated_at DESC, id DESC").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM products WHERE asset_id = ? ORDER BY updated_at DESC, id DESC",
                (asset_id,),
            ).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item["image_urls"] = json.loads(item.pop("image_urls_json") or "[]")
            item["has_discount"] = bool(item["has_discount"])
            item["confidence_flag"] = bool(item["confidence_flag"])
            items.append(item)
        return items
    finally:
        if close_conn:
            conn.close()


def get_product_by_url(asset_id: int, product_url: str, conn: sqlite3.Connection | None = None) -> dict[str, Any] | None:
    close_conn = conn is None
    conn = conn or _connect()
    try:
        row = conn.execute(
            "SELECT * FROM products WHERE asset_id = ? AND product_url = ?",
            (asset_id, product_url),
        ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["image_urls"] = json.loads(item.pop("image_urls_json") or "[]")
        item["has_discount"] = bool(item["has_discount"])
        item["confidence_flag"] = bool(item["confidence_flag"])
        return item
    finally:
        if close_conn:
            conn.close()


def upsert_product(asset_id: int, payload: Mapping[str, Any], *, source_model: str | None = None, confidence_flag: int = 0, status: str = "SUCCESS", conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    with _LOCK:
        close_conn = conn is None
        conn = conn or _connect()
        try:
            now = _utcnow()
            product_url = str(payload.get("product_url") or "").strip()
            if not product_url:
                raise ValueError("product_url is required")
            existing = get_product_by_url(asset_id, product_url, conn=conn)
            data = {
                "product_name": payload.get("product_name"),
                "description": payload.get("description"),
                "price": payload.get("price"),
                "original_price": payload.get("original_price"),
                "discounted_price": payload.get("discounted_price"),
                "discount_percent": payload.get("discount_percent"),
                "has_discount": int(bool(payload.get("has_discount"))),
                "stock_status": payload.get("stock_status"),
                "image_urls_json": json.dumps(list(payload.get("image_urls") or []), ensure_ascii=False),
                "source_model": source_model,
                "confidence_flag": int(bool(confidence_flag)),
                "status": status,
                "last_checked_at": now,
                "updated_at": now,
            }
            if existing:
                sets = ", ".join(f"{key} = ?" for key in data)
                values = list(data.values()) + [asset_id, product_url]
                conn.execute(
                    f"UPDATE products SET {sets} WHERE asset_id = ? AND product_url = ?",
                    values,
                )
                product_id = existing["id"]
            else:
                conn.execute(
                    """
                    INSERT INTO products (
                        asset_id, product_url, product_name, description, price, original_price,
                        discounted_price, discount_percent, has_discount, stock_status,
                        image_urls_json, source_model, confidence_flag, status, last_checked_at,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        asset_id,
                        product_url,
                        data["product_name"],
                        data["description"],
                        data["price"],
                        data["original_price"],
                        data["discounted_price"],
                        data["discount_percent"],
                        data["has_discount"],
                        data["stock_status"],
                        data["image_urls_json"],
                        data["source_model"],
                        data["confidence_flag"],
                        data["status"],
                        now,
                        now,
                        now,
                    ),
                )
                product_id = conn.execute(
                    "SELECT id FROM products WHERE asset_id = ? AND product_url = ?",
                    (asset_id, product_url),
                ).fetchone()[0]
            payload_json = json.dumps({"product_url": product_url, **dict(payload)}, ensure_ascii=False)
            conn.execute(
                """
                INSERT INTO product_snapshots (product_id, asset_id, snapshot_at, payload_json)
                VALUES (?, ?, ?, ?)
                """,
                (product_id, asset_id, now, payload_json),
            )
            conn.commit()
            result = get_product_by_url(asset_id, product_url, conn=conn)
            return result or {}
        finally:
            if close_conn:
                conn.close()


def delete_products_for_asset(asset_id: int, conn: sqlite3.Connection | None = None) -> None:
    with _LOCK:
        close_conn = conn is None
        conn = conn or _connect()
        try:
            conn.execute("DELETE FROM products WHERE asset_id = ?", (asset_id,))
            conn.commit()
        finally:
            if close_conn:
                conn.close()


def delete_products_not_in(asset_id: int, product_urls: Iterable[str], conn: sqlite3.Connection | None = None) -> None:
    with _LOCK:
        close_conn = conn is None
        conn = conn or _connect()
        try:
            urls = [url for url in product_urls if url]
            if not urls:
                return
            placeholders = ", ".join("?" for _ in urls)
            conn.execute(
                f"DELETE FROM products WHERE asset_id = ? AND product_url NOT IN ({placeholders})",
                (asset_id, *urls),
            )
            conn.commit()
        finally:
            if close_conn:
                conn.close()


def create_run(run_id: str, kind: str, asset_id: int | None = None) -> dict[str, Any]:
    with _LOCK:
        conn = _connect()
        try:
            now = _utcnow()
            conn.execute(
                """
                INSERT INTO runs (id, asset_id, kind, status, started_at, message)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (run_id, asset_id, kind, "running", now, None),
            )
            conn.commit()
            return get_run(run_id, conn=conn) or {}
        finally:
            conn.close()


def update_run(run_id: str, **fields: Any) -> dict[str, Any] | None:
    allowed = {
        "status",
        "message",
        "finished_at",
        "discovered_count",
        "extracted_count",
        "changed_count",
        "error",
    }
    payload = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not payload:
        return get_run(run_id)
    with _LOCK:
        conn = _connect()
        try:
            assignments = ", ".join(f"{key} = ?" for key in payload)
            values = list(payload.values()) + [run_id]
            conn.execute(f"UPDATE runs SET {assignments} WHERE id = ?", values)
            conn.commit()
            return get_run(run_id, conn=conn)
        finally:
            conn.close()


def get_run(run_id: str, conn: sqlite3.Connection | None = None) -> dict[str, Any] | None:
    close_conn = conn is None
    conn = conn or _connect()
    try:
        row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        return _row_to_dict(row)
    finally:
        if close_conn:
            conn.close()


def list_runs(limit: int = 20, asset_id: int | None = None) -> list[dict[str, Any]]:
    conn = _connect()
    try:
        if asset_id is None:
            rows = conn.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM runs WHERE asset_id = ? ORDER BY started_at DESC LIMIT ?",
                (asset_id, limit),
            ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def log_usage(provider: str, model: str, *, asset_id: int | None = None, product_url: str | None = None, kind: str = "extract") -> None:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                """
                INSERT INTO usage_log (created_at, provider, model, asset_id, product_url, kind)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (_utcnow(), provider, model, asset_id, product_url, kind),
            )
            conn.commit()
        finally:
            conn.close()


def count_usage(provider: str, *, since_iso: str | None = None, asset_id: int | None = None) -> int:
    conn = _connect()
    try:
        sql = "SELECT COUNT(*) AS count FROM usage_log WHERE provider = ?"
        params: list[Any] = [provider]
        if since_iso:
            sql += " AND created_at >= ?"
            params.append(since_iso)
        if asset_id is not None:
            sql += " AND asset_id = ?"
            params.append(asset_id)
        row = conn.execute(sql, tuple(params)).fetchone()
        return int(row["count"] if row else 0)
    finally:
        conn.close()


def _asset_name_from_url(url: str) -> str:
    from urllib.parse import urlparse

    parsed = urlparse(url)
    host = parsed.netloc.replace("www.", "")
    return host.split(".")[0].title() if host else url
