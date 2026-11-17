from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from sqlalchemy import create_engine, select, delete, func, update
from sqlalchemy.orm import sessionmaker, Session

from backend.settings import settings
from backend import product_changes
from backend.models import Asset, Product, ProductChange, Run, ProductSnapshot, UnverifiedUrl, UsageLog

DATABASE_URL = settings.database_url

# The one engine/session factory for the whole process (module2_store and
# everything else import these rather than building their own pools).
# pool_pre_ping: Postgres restarts / idle-connection reaping on the host
# would otherwise surface as a failed first query after a quiet period.
engine = create_engine(
    DATABASE_URL,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_pre_ping=True,
    pool_recycle=1800,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

_LOCK = threading.RLock()

def get_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _utcnow_dt() -> datetime:
    return datetime.now(timezone.utc)


def _utcnow() -> str:
    return _utcnow_dt().isoformat(timespec="seconds")


def _model_to_dict(obj: Any) -> dict[str, Any] | None:
    if obj is None:
        return None
    res = {}
    for c in obj.__table__.columns:
        val = getattr(obj, c.name)
        if isinstance(val, datetime):
            res[c.name] = val.isoformat(timespec="seconds")
        else:
            res[c.name] = val
    return res


def init_db(seed_assets: Iterable[dict[str, Any]] | None = None) -> None:
    # Schema is owned by Alembic (`alembic -c db/alembic.ini upgrade head`,
    # run as a one-off step before the app starts) — never create_all here,
    # which silently diverges from the migration history.
    with _LOCK:
        if seed_assets:
            with SessionLocal() as session:
                try:
                    for asset in seed_assets:
                        upsert_asset(
                            asset.get("url", ""),
                            name=asset.get("name"),
                            active=int(asset.get("active", 1)),
                            monitor_enabled=int(asset.get("monitor_enabled", 1)),
                            session=session,
                        )
                    session.commit()
                except Exception:
                    session.rollback()
                    raise


def list_assets(session: Session | None = None) -> list[dict[str, Any]]:
    close_session = session is None
    session = session or SessionLocal()
    try:
        assets = session.scalars(select(Asset).order_by(Asset.id.desc())).all()
        return [_model_to_dict(a) for a in assets]
    finally:
        if close_session:
            session.close()


def get_asset(asset_id: int, session: Session | None = None) -> dict[str, Any] | None:
    close_session = session is None
    session = session or SessionLocal()
    try:
        asset = session.get(Asset, asset_id)
        return _model_to_dict(asset)
    finally:
        if close_session:
            session.close()


def get_asset_by_url(url: str, session: Session | None = None) -> dict[str, Any] | None:
    close_session = session is None
    session = session or SessionLocal()
    try:
        asset = session.scalars(select(Asset).where(Asset.url == url)).first()
        return _model_to_dict(asset)
    finally:
        if close_session:
            session.close()


def upsert_asset(
    url: str,
    *,
    name: str | None = None,
    active: int = 1,
    monitor_enabled: int = 1,
    session: Session | None = None,
) -> dict[str, Any]:
    if not url:
        raise ValueError("Asset URL is required")
    with _LOCK:
        close_session = session is None
        session = session or SessionLocal()
        try:
            now = _utcnow_dt()
            asset = session.scalars(select(Asset).where(Asset.url == url)).first()
            if asset:
                if name is not None:
                    asset.name = name
                asset.active = bool(active)
                asset.monitor_enabled = bool(monitor_enabled)
                asset.updated_at = now
            else:
                asset = Asset(
                    name=name or _asset_name_from_url(url),
                    url=url,
                    active=bool(active),
                    monitor_enabled=bool(monitor_enabled),
                    created_at=now,
                    updated_at=now,
                )
                session.add(asset)
            session.commit()
            return _model_to_dict(asset) or {}
        except Exception:
            if close_session:
                session.rollback()
            raise
        finally:
            if close_session:
                session.close()


def update_asset(asset_id: int, **fields: Any) -> dict[str, Any] | None:
    allowed = {"name", "active", "monitor_enabled", "last_run_at", "last_status", "last_message", "last_product_count", "last_changed_count", "last_sheet_url", "last_sheet_at"}
    payload = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not payload:
        return get_asset(asset_id)
    with _LOCK:
        with SessionLocal() as session:
            try:
                now = _utcnow_dt()
                payload["updated_at"] = now
                asset = session.get(Asset, asset_id)
                if asset:
                    for k, v in payload.items():
                        setattr(asset, k, v)
                    session.commit()
                    return _model_to_dict(asset)
                return None
            except Exception:
                session.rollback()
                raise


def delete_asset(asset_id: int) -> None:
    with _LOCK:
        with SessionLocal() as session:
            try:
                asset = session.get(Asset, asset_id)
                if asset:
                    session.delete(asset)
                    session.commit()
            except Exception:
                session.rollback()
                raise

def delete_product(product_id: int, session: Session | None = None) -> bool:
    with _LOCK:
        close_session = session is None
        session = session or SessionLocal()
        try:
            from backend.models import Product
            obj = session.scalars(select(Product).where(Product.id == product_id)).first()
            if obj:
                session.delete(obj)
                session.commit()
                return True
            return False
        finally:
            if close_session:
                session.close()

def clear_products(asset_id: int, session: Session | None = None) -> int:
    with _LOCK:
        close_session = session is None
        session = session or SessionLocal()
        try:
            from backend.models import Product
            objs = session.scalars(select(Product).where(Product.asset_id == asset_id)).all()
            count = len(objs)
            for obj in objs:
                session.delete(obj)
            session.commit()
            return count
        finally:
            if close_session:
                session.close()

def update_product_manual(product_id: int, updates: dict[str, Any], session: Session | None = None) -> dict[str, Any] | None:
    with _LOCK:
        close_session = session is None
        session = session or SessionLocal()
        try:
            from backend.models import Product
            obj = session.scalars(select(Product).where(Product.id == product_id)).first()
            if not obj:
                return None
            for k, v in updates.items():
                if hasattr(obj, k):
                    setattr(obj, k, v)
            session.commit()
            return _model_to_dict(obj)
        finally:
            if close_session:
                session.close()

def list_products(asset_id: int | None = None, session: Session | None = None) -> list[dict[str, Any]]:
    close_session = session is None
    session = session or SessionLocal()
    try:
        stmt = (
            select(Product, Asset.name)
            .join(Asset, Asset.id == Product.asset_id)
            .order_by(Product.updated_at.desc(), Product.id.desc())
        )
        if asset_id is not None:
            stmt = stmt.where(Product.asset_id == asset_id)
        items = []
        for p, asset_name in session.execute(stmt).all():
            item = _model_to_dict(p)
            if item:
                item["asset_name"] = asset_name
                imgs = item.pop("image_urls_json", None)
                if isinstance(imgs, str):
                    item["image_urls"] = json.loads(imgs or "[]")
                else:
                    item["image_urls"] = imgs or []
                offers = item.pop("offers_json", None)
                if isinstance(offers, str):
                    item["offers"] = json.loads(offers or "[]")
                else:
                    item["offers"] = offers or []
                item["has_discount"] = bool(item.get("has_discount"))
                item["confidence_flag"] = bool(item.get("confidence_flag"))
                items.append(item)
        return items
    finally:
        if close_session:
            session.close()


def get_product_by_url(asset_id: int, product_url: str, session: Session | None = None) -> dict[str, Any] | None:
    close_session = session is None
    session = session or SessionLocal()
    try:
        product = session.scalars(
            select(Product).where(Product.asset_id == asset_id, Product.product_url == product_url)
        ).first()
        if not product:
            return None
        item = _model_to_dict(product)
        if item:
            imgs = item.pop("image_urls_json", None)
            if isinstance(imgs, str):
                item["image_urls"] = json.loads(imgs or "[]")
            else:
                item["image_urls"] = imgs or []
            offers = item.pop("offers_json", None)
            if isinstance(offers, str):
                item["offers"] = json.loads(offers or "[]")
            else:
                item["offers"] = offers or []
            item["has_discount"] = bool(item.get("has_discount"))
            item["confidence_flag"] = bool(item.get("confidence_flag"))
        return item
    finally:
        if close_session:
            session.close()

def list_unverified_urls(asset_id: int | None = None, session: Session | None = None) -> list[dict[str, Any]]:
    close_session = session is None
    session = session or SessionLocal()
    try:
        from backend.models import UnverifiedUrl
        stmt = select(UnverifiedUrl).order_by(UnverifiedUrl.id.desc())
        if asset_id is not None:
            stmt = stmt.where(UnverifiedUrl.asset_id == asset_id)
        return [_model_to_dict(u) for u in session.scalars(stmt).all()]
    finally:
        if close_session:
            session.close()

def get_unverified_url(url_id: int, session: Session | None = None) -> dict[str, Any] | None:
    close_session = session is None
    session = session or SessionLocal()
    try:
        from backend.models import UnverifiedUrl
        obj = session.get(UnverifiedUrl, url_id)
        return _model_to_dict(obj) if obj else None
    finally:
        if close_session:
            session.close()


def upsert_unverified_url(asset_id: int, url: str, reason: str | None = None, session: Session | None = None):
    with _LOCK:
        close_session = session is None
        session = session or SessionLocal()
        try:
            from backend.models import UnverifiedUrl
            obj = session.scalars(select(UnverifiedUrl).where(UnverifiedUrl.asset_id == asset_id, UnverifiedUrl.url == url)).first()
            if not obj:
                obj = UnverifiedUrl(asset_id=asset_id, url=url, reason=reason)
                session.add(obj)
            else:
                obj.reason = reason
            session.commit()
        finally:
            if close_session:
                session.close()

def delete_unverified_url(url_id: int, session: Session | None = None):
    with _LOCK:
        close_session = session is None
        session = session or SessionLocal()
        try:
            from backend.models import UnverifiedUrl
            obj = session.scalars(select(UnverifiedUrl).where(UnverifiedUrl.id == url_id)).first()
            if obj:
                session.delete(obj)
                session.commit()
        finally:
            if close_session:
                session.close()

def upsert_product(
    asset_id: int,
    payload: Mapping[str, Any],
    *,
    source_model: str | None = None,
    confidence_flag: int = 0,
    status: str = "SUCCESS",
    run_id: str | None = None,
    record_new: bool = False,
    session: Session | None = None,
) -> dict[str, Any]:
    """Inserts/updates the product and records what changed since the last
    run as ProductChange rows (see backend/product_changes.py). The returned
    dict carries those under "changes" (a list of summary strings).

    record_new: emit a "new" change for a product not seen before. Callers
    pass False on a store's first (baseline) run, when every product is
    "new" and that's not news."""
    with _LOCK:
        close_session = session is None
        session = session or SessionLocal()
        try:
            now = _utcnow_dt()
            product_url = str(payload.get("product_url") or "").strip()
            if not product_url:
                raise ValueError("product_url is required")

            product = session.scalars(
                select(Product).where(Product.asset_id == asset_id, Product.product_url == product_url)
            ).first()
            if product is None:
                # Rows saved before product identity was pinned to the
                # discovered URL may carry the page's own URL form (typically
                # a trailing slash); re-key instead of forking a duplicate.
                product = session.scalars(
                    select(Product).where(Product.asset_id == asset_id, Product.product_url == product_url + "/")
                ).first()
                if product is not None:
                    product.product_url = product_url

            image_urls = list(payload.get("image_urls") or [])
            offers = list(payload.get("offers") or [])
            changes: list[dict[str, Any]] = []

            if product:
                previous = {
                    "price": product.price,
                    "currency": product.currency,
                    "stock_status": product.stock_status,
                    "has_discount": product.has_discount,
                    "discount_percent": product.discount_percent,
                    "original_price": product.original_price,
                    "discounted_price": product.discounted_price,
                    "offers": product.offers_json or [],
                }
                if product.status == "DELISTED":
                    changes.append(product_changes.relisted_change(payload))
                changes.extend(product_changes.diff_product(previous, payload))

                product.product_name = payload.get("product_name")
                product.description = payload.get("description")
                product.price = payload.get("price")
                product.currency = payload.get("currency")
                product.original_price = payload.get("original_price")
                product.discounted_price = payload.get("discounted_price")
                product.discount_percent = payload.get("discount_percent")
                product.has_discount = bool(payload.get("has_discount"))
                product.stock_status = payload.get("stock_status")
                product.image_urls_json = image_urls
                product.offers_json = offers
                product.source_model = source_model
                product.confidence_flag = bool(confidence_flag)
                product.status = status
                product.delisted_at = None
                product.last_checked_at = now
                product.updated_at = now
            else:
                product = Product(
                    asset_id=asset_id,
                    product_url=product_url,
                    product_name=payload.get("product_name"),
                    description=payload.get("description"),
                    price=payload.get("price"),
                    currency=payload.get("currency"),
                    original_price=payload.get("original_price"),
                    discounted_price=payload.get("discounted_price"),
                    discount_percent=payload.get("discount_percent"),
                    has_discount=bool(payload.get("has_discount")),
                    stock_status=payload.get("stock_status"),
                    image_urls_json=image_urls,
                    offers_json=offers,
                    source_model=source_model,
                    confidence_flag=bool(confidence_flag),
                    status=status,
                    last_checked_at=now,
                    created_at=now,
                    updated_at=now,
                )
                session.add(product)
                if record_new:
                    changes.append(product_changes.new_product_change(payload))

            session.flush()

            payload_json = {"product_url": product_url, **dict(payload)}
            snapshot = ProductSnapshot(
                product_id=product.id,
                asset_id=asset_id,
                snapshot_at=now,
                payload_json=payload_json
            )
            session.add(snapshot)
            for change in changes:
                session.add(ProductChange(
                    asset_id=asset_id, product_id=product.id, run_id=run_id, detected_at=now, **change,
                ))
            session.commit()

            saved = get_product_by_url(asset_id, product_url, session=session) or {}
            saved["changes"] = [change["summary"] for change in changes]
            return saved
        except Exception:
            if close_session:
                session.rollback()
            raise
        finally:
            if close_session:
                session.close()


# A complete run that suddenly can't find more than this share of a store's
# products is far more likely a discovery failure (site down, blocked,
# sitemap moved) than a mass delisting, so reconciliation is skipped.
_MAX_DELIST_SHARE = 0.5


def reconcile_missing_products(
    asset_id: int, seen_urls: Iterable[str], *, run_id: str | None = None, session: Session | None = None,
) -> dict[str, Any]:
    """After a complete (non-truncated) run: products the run no longer
    found are marked DELISTED with a "delisted" change. Products with no
    price are junk rows from before the price gate existed (policy pages,
    stray assets) and are deleted silently instead."""
    seen = set(seen_urls)
    with _LOCK:
        close_session = session is None
        session = session or SessionLocal()
        try:
            now = _utcnow_dt()
            listed = session.scalars(
                select(Product).where(Product.asset_id == asset_id, Product.status != "DELISTED")
            ).all()
            missing = [p for p in listed if p.product_url not in seen]
            junk = [p for p in missing if p.price is None]
            gone = [p for p in missing if p.price is not None]
            priced = [p for p in listed if p.price is not None]
            if gone and len(gone) > 5 and len(gone) > _MAX_DELIST_SHARE * len(priced):
                for product in junk:
                    session.delete(product)
                session.commit()
                return {
                    "delisted": 0, "purged": len(junk),
                    "skipped": f"{len(gone)} of {len(priced)} products not found — treating as a discovery failure, not delisting",
                }
            for product in junk:
                session.delete(product)
            for product in gone:
                product.status = "DELISTED"
                product.delisted_at = now
                session.add(ProductChange(
                    asset_id=asset_id, product_id=product.id, run_id=run_id, detected_at=now,
                    **product_changes.delisted_change({"price": product.price, "currency": product.currency}),
                ))
            session.commit()
            return {"delisted": len(gone), "purged": len(junk), "skipped": None}
        except Exception:
            if close_session:
                session.rollback()
            raise
        finally:
            if close_session:
                session.close()


def purge_priceless_product(asset_id: int, product_url: str, session: Session | None = None) -> bool:
    """Deletes the product row for this URL if it has no price — a junk row
    saved before the price gate existed, now that the URL is known not to be
    a product. A real product (it has a price) is kept even if this run
    couldn't read it; its URL goes to Unverified instead."""
    with _LOCK:
        close_session = session is None
        session = session or SessionLocal()
        try:
            product = session.scalars(
                select(Product).where(Product.asset_id == asset_id, Product.product_url == product_url)
            ).first()
            if product is None or product.price is not None:
                return False
            session.delete(product)
            session.commit()
            return True
        finally:
            if close_session:
                session.close()


def delete_unverified_for_url(asset_id: int, url: str, session: Session | None = None) -> None:
    with _LOCK:
        close_session = session is None
        session = session or SessionLocal()
        try:
            session.execute(delete(UnverifiedUrl).where(UnverifiedUrl.asset_id == asset_id, UnverifiedUrl.url == url))
            session.commit()
        finally:
            if close_session:
                session.close()


def list_product_changes(
    asset_id: int | None = None,
    *,
    limit: int = 200,
    since: datetime | None = None,
    run_id: str | None = None,
    session: Session | None = None,
) -> list[dict[str, Any]]:
    close_session = session is None
    session = session or SessionLocal()
    try:
        stmt = (
            select(ProductChange, Product.product_name, Product.product_url, Asset.name, Asset.url)
            .join(Product, Product.id == ProductChange.product_id)
            .join(Asset, Asset.id == ProductChange.asset_id)
            .order_by(ProductChange.detected_at.desc(), ProductChange.id.desc())
            .limit(limit)
        )
        if asset_id is not None:
            stmt = stmt.where(ProductChange.asset_id == asset_id)
        if since is not None:
            stmt = stmt.where(ProductChange.detected_at >= since)
        if run_id is not None:
            stmt = stmt.where(ProductChange.run_id == run_id)
        rows = []
        for change, product_name, product_url, asset_name, asset_url in session.execute(stmt).all():
            item = _model_to_dict(change) or {}
            item.update(product_name=product_name, product_url=product_url, asset_name=asset_name or asset_url)
            rows.append(item)
        return rows
    finally:
        if close_session:
            session.close()


def get_product_history(product_id: int, *, limit: int = 200, session: Session | None = None) -> list[dict[str, Any]]:
    """Price/stock over time for one product, oldest first, from the
    per-run snapshots upsert_product writes."""
    close_session = session is None
    session = session or SessionLocal()
    try:
        snapshots = session.scalars(
            select(ProductSnapshot)
            .where(ProductSnapshot.product_id == product_id)
            .order_by(ProductSnapshot.snapshot_at.desc())
            .limit(limit)
        ).all()
        history = []
        for snap in reversed(snapshots):
            data = snap.payload_json or {}
            history.append({
                "snapshot_at": snap.snapshot_at.isoformat(timespec="seconds"),
                "price": data.get("price"),
                "currency": data.get("currency"),
                "stock_status": data.get("stock_status"),
                "has_discount": bool(data.get("has_discount")),
                "discount_percent": data.get("discount_percent"),
            })
        return history
    finally:
        if close_session:
            session.close()


def delete_products_for_asset(asset_id: int, session: Session | None = None) -> None:
    with _LOCK:
        close_session = session is None
        session = session or SessionLocal()
        try:
            session.execute(delete(Product).where(Product.asset_id == asset_id))
            session.commit()
        except Exception:
            if close_session:
                session.rollback()
            raise
        finally:
            if close_session:
                session.close()


def delete_products_not_in(asset_id: int, product_urls: Iterable[str], session: Session | None = None) -> None:
    with _LOCK:
        close_session = session is None
        session = session or SessionLocal()
        try:
            urls = [url for url in product_urls if url]
            if not urls:
                return
            session.execute(
                delete(Product).where(Product.asset_id == asset_id, Product.product_url.notin_(urls))
            )
            session.commit()
        except Exception:
            if close_session:
                session.rollback()
            raise
        finally:
            if close_session:
                session.close()


def create_run(run_id: str, kind: str, asset_id: int | None = None) -> dict[str, Any]:
    with _LOCK:
        with SessionLocal() as session:
            try:
                now = _utcnow_dt()
                run = Run(
                    id=run_id,
                    asset_id=asset_id,
                    kind=kind,
                    status="running",
                    started_at=now,
                    heartbeat_at=now,
                    message=None
                )
                session.add(run)
                session.commit()
                return get_run(run_id, session=session) or {}
            except Exception:
                session.rollback()
                raise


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
        with SessionLocal() as session:
            try:
                run = session.get(Run, run_id)
                if run:
                    for k, v in payload.items():
                        setattr(run, k, v)
                    run.heartbeat_at = _utcnow_dt()
                    session.commit()
                    return _model_to_dict(run)
                return None
            except Exception:
                session.rollback()
                raise


def get_run(run_id: str, session: Session | None = None) -> dict[str, Any] | None:
    close_session = session is None
    session = session or SessionLocal()
    try:
        run = session.get(Run, run_id)
        return _model_to_dict(run)
    finally:
        if close_session:
            session.close()


def list_runs(limit: int = 20, asset_id: int | None = None) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        stmt = select(Run).order_by(Run.started_at.desc()).limit(limit)
        if asset_id is not None:
            stmt = stmt.where(Run.asset_id == asset_id)
        runs = session.scalars(stmt).all()
        return [_model_to_dict(r) for r in runs if r]


@contextmanager
def _session_scope(session: Session | None):
    """Yields the caller's session untouched, or a fresh one that is closed
    afterwards."""
    if session is not None:
        yield session
        return
    with SessionLocal() as own:
        yield own


def touch_run(run_id: str, session: Session | None = None) -> None:
    """Heartbeat: marks a running Run as still alive (see Run.heartbeat_at)."""
    with _session_scope(session) as session:
        session.execute(
            update(Run).where(Run.id == run_id, Run.status == "running").values(heartbeat_at=_utcnow_dt())
        )
        session.commit()


def _stale_cutoff() -> datetime:
    return _utcnow_dt() - timedelta(minutes=settings.run_stale_minutes)


def fail_stale_runs(asset_id: int | None = None, session: Session | None = None) -> int:
    """Marks 'running' rows with no heartbeat for RUN_STALE_MINUTES as failed.

    A run whose process died (crash, OOM kill, container redeploy) never
    reaches its own failure handler, so without this its row would stay
    'running' forever and has_active_run() would block every later run for
    that store, the weekly monitor included. Returns how many were failed.
    """
    stmt = (
        update(Run)
        .where(
            Run.status == "running",
            func.coalesce(Run.heartbeat_at, Run.started_at) < _stale_cutoff(),
        )
        .values(
            status="failed",
            finished_at=_utcnow_dt(),
            error="Run stopped responding (process exited before finishing)",
            message="Extraction interrupted",
        )
    )
    if asset_id is not None:
        stmt = stmt.where(Run.asset_id == asset_id)
    with _session_scope(session) as session:
        result = session.execute(stmt)
        session.commit()
        return result.rowcount or 0


def has_active_run(asset_id: int, session: Session | None = None) -> bool:
    """True if a live Run row for this asset is still status='running'.

    Backed by the DB (not an in-memory set) so it also catches a race
    between a manually-triggered extraction and the Celery weekly monitor —
    those run in separate processes and can't share in-memory state. Rows
    whose heartbeat went stale are failed first, so a crashed run can't lock
    its store out forever.
    """
    fail_stale_runs(asset_id, session=session)
    with _session_scope(session) as session:
        existing = session.scalars(
            select(Run.id).where(Run.asset_id == asset_id, Run.status == "running")
        ).first()
        return existing is not None


def log_usage(
    provider: str,
    model: str,
    *,
    asset_id: int | None = None,
    product_url: str | None = None,
    kind: str = "extract",
) -> None:
    with _LOCK:
        with SessionLocal() as session:
            try:
                usage = UsageLog(
                    created_at=_utcnow_dt(),
                    provider=provider,
                    model=model,
                )
                session.add(usage)
                session.commit()
            except Exception:
                session.rollback()
                raise


def count_usage(provider: str, *, since_iso: str | None = None, asset_id: int | None = None) -> int:
    with SessionLocal() as session:
        stmt = select(func.count(UsageLog.id)).where(UsageLog.provider == provider)
        if since_iso:
            try:
                dt = datetime.fromisoformat(since_iso.replace("Z", "+00:00"))
                stmt = stmt.where(UsageLog.created_at >= dt)
            except ValueError:
                pass
        
        count = session.execute(stmt).scalar()
        return count or 0


def _asset_name_from_url(url: str) -> str:
    from urllib.parse import urlparse

    parsed = urlparse(url)
    host = parsed.netloc.replace("www.", "")
    return host.split(".")[0].title() if host else url
