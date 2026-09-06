from __future__ import annotations

import json
import os
import threading
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from sqlalchemy import create_engine, select, delete, func
from sqlalchemy.orm import sessionmaker, Session

from backend.settings import settings
from backend.models import Base, Asset, Product, Run, ProductSnapshot, UsageLog

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://arcagent:arcpassword@localhost:5432/arcagent")

connect_args = {}
if DATABASE_URL.startswith("sqlite"):
    connect_args["check_same_thread"] = False

engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

_LOCK = threading.RLock()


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
    with _LOCK:
        Base.metadata.create_all(bind=engine)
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
    allowed = {"name", "active", "monitor_enabled", "last_run_at", "last_status", "last_message", "last_product_count", "last_changed_count"}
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


def list_products(asset_id: int | None = None, session: Session | None = None) -> list[dict[str, Any]]:
    close_session = session is None
    session = session or SessionLocal()
    try:
        stmt = select(Product).order_by(Product.updated_at.desc(), Product.id.desc())
        if asset_id is not None:
            stmt = stmt.where(Product.asset_id == asset_id)
        products = session.scalars(stmt).all()
        items = []
        for p in products:
            item = _model_to_dict(p)
            if item:
                imgs = item.pop("image_urls_json", None)
                if isinstance(imgs, str):
                    item["image_urls"] = json.loads(imgs or "[]")
                else:
                    item["image_urls"] = imgs or []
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
            item["has_discount"] = bool(item.get("has_discount"))
            item["confidence_flag"] = bool(item.get("confidence_flag"))
        return item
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
    session: Session | None = None,
) -> dict[str, Any]:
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
            
            image_urls = list(payload.get("image_urls") or [])
            
            if product:
                product.product_name = payload.get("product_name")
                product.description = payload.get("description")
                product.price = payload.get("price")
                product.original_price = payload.get("original_price")
                product.discounted_price = payload.get("discounted_price")
                product.discount_percent = payload.get("discount_percent")
                product.has_discount = bool(payload.get("has_discount"))
                product.stock_status = payload.get("stock_status")
                product.image_urls_json = image_urls
                product.source_model = source_model
                product.confidence_flag = bool(confidence_flag)
                product.status = status
                product.last_checked_at = now
                product.updated_at = now
            else:
                product = Product(
                    asset_id=asset_id,
                    product_url=product_url,
                    product_name=payload.get("product_name"),
                    description=payload.get("description"),
                    price=payload.get("price"),
                    original_price=payload.get("original_price"),
                    discounted_price=payload.get("discounted_price"),
                    discount_percent=payload.get("discount_percent"),
                    has_discount=bool(payload.get("has_discount")),
                    stock_status=payload.get("stock_status"),
                    image_urls_json=image_urls,
                    source_model=source_model,
                    confidence_flag=bool(confidence_flag),
                    status=status,
                    last_checked_at=now,
                    created_at=now,
                    updated_at=now,
                )
                session.add(product)
                
            session.flush()
            
            payload_json = {"product_url": product_url, **dict(payload)}
            snapshot = ProductSnapshot(
                product_id=product.id,
                asset_id=asset_id,
                snapshot_at=now,
                payload_json=payload_json
            )
            session.add(snapshot)
            session.commit()
            
            return get_product_by_url(asset_id, product_url, session=session) or {}
        except Exception:
            if close_session:
                session.rollback()
            raise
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
