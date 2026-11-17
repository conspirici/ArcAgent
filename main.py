from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict
import urllib.parse
import socket
import ipaddress
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel

from backend.logging_utils import configure_logging, get_logger
from backend.settings import settings
from backend.module2_api import router as ecom_router, public_router as email_public_router
from backend.notification_api import router as notification_router
from backend.setup_api import router as setup_router, global_router as setup_global_router
from backend.auth import get_current_user, get_current_user_ws
from fastapi import Depends, APIRouter

from backend.module2_store import get_email_overview, init_module2_store
from backend.db import (
    create_run,
    delete_asset,
    delete_products_not_in,
    get_asset,
    get_asset_by_url,
    get_run,
    fail_stale_runs,
    has_active_run,
    init_db,
    touch_run,
    list_assets,
    list_products,
    list_runs,
    log_usage,
    update_asset,
    update_run,
    upsert_asset,
    upsert_product,
)
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = BASE_DIR / "frontend"

configure_logging(level=settings.log_level, stream=sys.stdout)
logger = get_logger("arcagent.main")

app = FastAPI(title="ArcAgent", version="1.0.0")
app.include_router(ecom_router, dependencies=[Depends(get_current_user)])
app.include_router(email_public_router)  # Gmail OAuth callback only; Google's redirect carries no token
app.include_router(setup_router, dependencies=[Depends(get_current_user)])
app.include_router(setup_global_router, dependencies=[Depends(get_current_user)])
app.include_router(notification_router, prefix="/api/notifications", dependencies=[Depends(get_current_user)])

main_api_router = APIRouter(dependencies=[Depends(get_current_user)])
# Included at the bottom of this file, after its routes are defined: older
# FastAPI versions copy a router's routes at include time.

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=settings.cors_origin_regex,
    # Auth is a Bearer token, never a cookie, so credentialed CORS is off.
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    # The web app reads the export's filename from here (cross-origin).
    expose_headers=["Content-Disposition"],
)

class IntelligenceWSManager:
    """Broadcasts scrape progress (new products, run start/finish) to every
    connected /ws/intelligence client, in-process. Runs in the same asyncio
    event loop as run_extraction_for_asset, so no external pub/sub (Redis
    etc.) is needed — this only covers extractions triggered through the API
    process itself (manual "Add & Scrape" / "Scrape now"), not the Celery
    weekly monitor, which runs in a separate worker process nobody is
    watching live."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)

    async def broadcast(self, message: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        for ws in self._connections:
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._connections.discard(ws)


ws_manager = IntelligenceWSManager()

BACKGROUND_TASKS: set[asyncio.Task[Any]] = set()
RUN_STATE: dict[str, Any] = {
    "status": "idle",
    "phase": "idle",
    "message": "Ready",
    "asset_id": None,
    "asset_name": None,
    "url": None,
    "run_id": None,
    "updated_at": datetime.utcnow().isoformat(timespec="seconds"),
}
LOG_BUFFER: list[dict[str, Any]] = []


class AssetCreate(BaseModel):
    name: str | None = None
    url: str
    active: bool = True
    monitor_enabled: bool = True
    scrape_now: bool = False


class AssetUpdate(BaseModel):
    name: str | None = None
    active: bool | None = None
    monitor_enabled: bool | None = None


class ExtractRequest(BaseModel):
    model: str | None = None


def log(message: str, level: str = "INFO") -> None:
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = {"timestamp": stamp, "level": level, "message": message}
    LOG_BUFFER.append(entry)
    del LOG_BUFFER[:-500]
    logger.log(getattr(logging, level.upper(), logging.INFO), message, extra={"timestamp": stamp})


def set_state(**fields: Any) -> None:
    RUN_STATE.update(fields)
    RUN_STATE["updated_at"] = datetime.utcnow().isoformat(timespec="seconds")


def schedule_background(coro: Any) -> None:
    task = asyncio.create_task(coro)
    BACKGROUND_TASKS.add(task)

    def _consume_exception(done: asyncio.Task) -> None:
        try:
            done.result()
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            log(f"Background task failed: {exc}", level="WARNING")
        finally:
            BACKGROUND_TASKS.discard(done)

    task.add_done_callback(_consume_exception)





def asset_row(asset: dict[str, Any]) -> dict[str, Any]:
    return {
        **asset,
        "active": bool(asset.get("active")),
        "monitor_enabled": bool(asset.get("monitor_enabled")),
    }


def product_row(product: dict[str, Any], asset_name: str | None = None) -> dict[str, Any]:
    row = dict(product)
    if asset_name is not None:
        row["asset_name"] = asset_name
    if isinstance(row.get("image_urls"), list):
        row["image_urls"] = row["image_urls"]
    offers = row.get("offers") if isinstance(row.get("offers"), list) else []
    row["offers"] = offers
    row["variant_count"] = len(offers)
    prices = [o["price"] for o in offers if isinstance(o, dict) and o.get("price") is not None]
    row["price_range"] = f"{min(prices)}-{max(prices)}" if prices else None
    return row


def csv_bytes(rows: list[dict[str, Any]]) -> bytes:
    """Summary export: one row per product. `all_offers` keeps every
    price point (label:price, pipe-separated) so nothing found on the page
    is silently dropped even in the one-row-per-product view — see
    download_offers.csv for the fully lossless one-row-per-offer export."""
    columns = [
        "product_name",
        "product_url",
        "description",
        "price",
        "currency",
        "original_price",
        "discounted_price",
        "discount_percent",
        "has_discount",
        "stock_status",
        "variant_count",
        "price_range",
        "all_offers",
        "image_urls",
        "source_model",
        "confidence_flag",
        "status",
        "last_checked_at",
    ]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns)
    writer.writeheader()
    for row in rows:
        serial = dict(row)
        serial["image_urls"] = " | ".join(serial.get("image_urls") or [])
        offers = serial.get("offers") or []
        serial["all_offers"] = " | ".join(
            f"{(o.get('raw_label') or 'default')}:{o.get('price')}"
            + (f" (was {o.get('compare_at_price')})" if o.get("compare_at_price") else "")
            + f" [{o.get('availability_raw') or 'unknown'}]"
            for o in offers if isinstance(o, dict)
        )
        writer.writerow({key: serial.get(key) for key in columns})
    return buffer.getvalue().encode("utf-8")


def offers_csv_bytes(rows: list[dict[str, Any]]) -> bytes:
    """Lossless export: one row per purchasable option found on the page
    (every variant, every subscription/one-time split), not per product."""
    columns = [
        "product_name",
        "product_url",
        "raw_label",
        "price",
        "compare_at_price",
        "currency",
        "availability_raw",
        "is_default",
        "stock_status",
        "source_model",
        "last_checked_at",
    ]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns)
    writer.writeheader()
    for row in rows:
        offers = row.get("offers") or []
        if not offers:
            writer.writerow({
                "product_name": row.get("product_name"),
                "product_url": row.get("product_url"),
                "raw_label": None,
                "price": row.get("price"),
                "compare_at_price": row.get("original_price"),
                "currency": None,
                "availability_raw": row.get("stock_status"),
                "is_default": True,
                "stock_status": row.get("stock_status"),
                "source_model": row.get("source_model"),
                "last_checked_at": row.get("last_checked_at"),
            })
            continue
        for offer in offers:
            if not isinstance(offer, dict):
                continue
            writer.writerow({
                "product_name": row.get("product_name"),
                "product_url": row.get("product_url"),
                "raw_label": offer.get("raw_label"),
                "price": offer.get("price"),
                "compare_at_price": offer.get("compare_at_price"),
                "currency": offer.get("currency"),
                "availability_raw": offer.get("availability_raw"),
                "is_default": offer.get("is_default"),
                "stock_status": row.get("stock_status"),
                "source_model": row.get("source_model"),
                "last_checked_at": row.get("last_checked_at"),
            })
    return buffer.getvalue().encode("utf-8")


def _notify_product_changes(asset: dict[str, Any], changes: list[dict[str, Any]]) -> None:
    """One in-app notification per run that found changes, e.g.
    "Allbirds: 3 price changes, 1 out of stock"."""
    from backend.notification_api import create_notification
    from backend.product_changes import summarize_counts

    if not changes:
        return
    store = asset.get("name") or asset.get("url")
    examples = "; ".join(f"{c.get('product_name') or 'Product'}: {c['summary']}" for c in changes[:3])
    more = f" (+{len(changes) - 3} more)" if len(changes) > 3 else ""
    try:
        create_notification(
            title=f"{store}: {summarize_counts(changes)}",
            message=f"{examples}{more}",
            type="PRODUCT_CHANGES",
            action_url="/intelligence",
        )
    except Exception as exc:
        log(f"Failed to create product-change notification for {store}: {exc}", level="WARNING")


def _notify_run_finished(asset: dict[str, Any], *, first_run: bool, extracted: int, discovered: int) -> None:
    """Bell item for a run that found nothing new, so every scrape (manual or
    the weekly monitor) reports back; runs with changes use
    _notify_product_changes instead."""
    from backend.notification_api import create_notification

    store = asset.get("name") or asset.get("url")
    if first_run:
        title = f"{store}: first scrape done"
        message = f"Saved {extracted} of {discovered} products. Future runs will report price and stock changes."
    else:
        title = f"{store}: no changes"
        message = f"Checked {extracted} of {discovered} products. Prices and stock are the same as last time."
    create_notification(title=title, message=message, type="SCRAPE_COMPLETE", action_url="/intelligence")


def _notify_run_failed(asset: dict[str, Any]) -> None:
    from backend.notification_api import create_notification

    store = asset.get("name") or asset.get("url")
    create_notification(
        title=f"{store}: scrape failed",
        message="The run stopped before finishing. Open Competitor Intelligence to see the error and try again.",
        type="SCRAPE_FAILED",
        action_url="/intelligence",
    )


async def run_extraction_for_asset(asset_id: int, *, kind: str = "extract") -> dict[str, Any]:
    asset = get_asset(asset_id)
    if not asset:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Asset not found")
    url = asset["url"]
    if has_active_run(asset_id):
        # Nothing stopped two runs from being kicked off for the same store
        # (e.g. "Add & Scrape" auto-starting one, then a manual "Scrape"
        # click starting a second) — both would crawl the same product URLs
        # at once, doubling load on the target site and causing timeouts.
        # DB-backed (not an in-memory set) so this also catches a collision
        # with the separate Celery worker process's weekly monitor run.
        log(f"Skipped {kind} for {asset.get('name') or url}: extraction already in progress", level="WARNING")
        return {"skipped": True, "reason": "already_running"}
    run_id = str(uuid.uuid4())
    create_run(run_id, kind, asset_id)
    set_state(
        status="running",
        phase="discovering",
        message=f"Discovering products on {asset.get('name') or url}",
        asset_id=asset_id,
        asset_name=asset.get("name"),
        url=url,
        run_id=run_id,
        total=None,
        done=0,
    )
    await ws_manager.broadcast({
        "type": "run_started",
        "asset_id": asset_id,
        "asset_name": asset.get("name"),
        "run_id": run_id,
    })
    try:
        from backend.extractor import (
            MAX_CONCURRENT_EXTRACTIONS, NoProductDataError, SharedCrawler, discover_products, extract_product, result_has_price,
        )
        from backend.db import (
            delete_unverified_for_url, list_product_changes, purge_priceless_product, reconcile_missing_products,
            upsert_unverified_url,
        )

        # A store's first successful run is its baseline: every product is
        # "new" then, which isn't news, so "new product" changes are only
        # recorded once the store has been extracted before.
        record_new = (asset.get("last_product_count") or 0) > 0

        # Step 1: Discover product URLs
        log(f"Discovering product URLs for {url}...")
        discovery = await discover_products(url)
        product_urls = discovery.urls
        discovered_count = len(product_urls)
        log(f"Discovered {discovered_count} product URLs for {url} (via {discovery.source})")
        if discovery.truncated:
            log(
                f"{url} has more than {discovered_count} products; only the first {discovered_count} are monitored "
                f"(raise MODULE1_MAX_PRODUCTS to cover the rest)",
                level="WARNING",
            )

        update_run(run_id, discovered_count=discovered_count, message=f"Found {discovered_count} product URLs")
        set_state(
            phase="extracting",
            message=f"Extracting {discovered_count} products from {asset.get('name') or url}",
            url=url,
            total=discovered_count,
            done=0,
        )
        await ws_manager.broadcast({
            "type": "run_progress",
            "asset_id": asset_id,
            "run_id": run_id,
            "done": 0,
            "total": discovered_count,
        })

        # Step 2: Extract products with MAX_CONCURRENT_EXTRACTIONS concurrent
        # pipelines. This only bounds how many products are in flight at
        # once (cheap: static fetches, Groq calls) — it deliberately does
        # NOT bound how many real browsers get launched, since a store
        # where most products resolve via the Shopify/JSON-LD tiers
        # shouldn't be throttled down to browser-render concurrency for no
        # reason. Actual renders are capped separately (and lower) by
        # extractor.RENDER_GATE, which every product pipeline funnels
        # through if it needs to render at all — that's what keeps RAM
        # bounded regardless of how high this number is.
        semaphore = asyncio.Semaphore(MAX_CONCURRENT_EXTRACTIONS)
        shared_crawler = SharedCrawler()
        extracted_count = 0
        changed_products = 0

        def mark_unverified(product_url: str, reason: str) -> None:
            # A URL that turned out not to be a product also takes any
            # priceless junk row saved for it before the price gate existed.
            purge_priceless_product(asset_id, product_url)
            upsert_unverified_url(asset_id, product_url, reason=reason)

        processed_count = 0
        last_heartbeat = asyncio.get_running_loop().time()

        async def extract_one(product_url: str) -> None:
            # Every attempt (saved, unverified or failed) advances the live
            # done/total progress shown in the web app.
            nonlocal processed_count, last_heartbeat
            try:
                await _extract_one(product_url)
            finally:
                processed_count += 1
                set_state(done=processed_count)
                now = asyncio.get_running_loop().time()
                if now - last_heartbeat >= 30:
                    last_heartbeat = now
                    touch_run(run_id)
                await ws_manager.broadcast({
                    "type": "run_progress",
                    "asset_id": asset_id,
                    "run_id": run_id,
                    "done": processed_count,
                    "total": discovered_count,
                })

        async def _extract_one(product_url: str) -> None:
            nonlocal extracted_count, changed_products
            async with semaphore:
                try:
                    result = await extract_product(product_url, asset_id=asset_id, crawler=shared_crawler)
                except NoProductDataError as exc:
                    mark_unverified(product_url, str(exc))
                    return
                except Exception as exc:
                    log(f"Failed to extract {product_url}: {exc}", level="WARNING")
                    upsert_unverified_url(asset_id, product_url, reason=str(exc))
                    return
                if not result_has_price(result):
                    mark_unverified(product_url, "No price found on page")
                    return
                saved = upsert_product(
                    asset_id,
                    result,
                    source_model=result.get("source_model", "unknown"),
                    confidence_flag=int(bool(result.get("confidence_flag"))),
                    status="SUCCESS",
                    run_id=run_id,
                    record_new=record_new,
                )
                delete_unverified_for_url(asset_id, product_url)
                extracted_count += 1
                if saved.get("changes"):
                    changed_products += 1
                await ws_manager.broadcast({
                    "type": "product",
                    "asset_id": asset_id,
                    "run_id": run_id,
                    "product": product_row(saved, asset.get("name")),
                })

        # Run extraction tasks
        try:
            tasks = [extract_one(pu) for pu in product_urls]
            await asyncio.gather(*tasks)
        finally:
            await shared_crawler.close()

        # Step 3: Products this run no longer found are delisted — but only
        # when discovery saw the whole store (not truncated, not empty).
        delisted_count = 0
        if discovery.truncated or not product_urls:
            log(f"Skipped delisting check for {url}: discovery was {'truncated' if product_urls else 'empty'}", level="WARNING")
        else:
            reconciled = reconcile_missing_products(asset_id, product_urls, run_id=run_id)
            delisted_count = reconciled["delisted"]
            if reconciled.get("skipped"):
                log(f"Skipped delisting for {url}: {reconciled['skipped']}", level="WARNING")
            if reconciled["purged"]:
                log(f"Removed {reconciled['purged']} non-product rows for {url}")
        changed_count = changed_products + delisted_count

        # Step 4: Update records
        summary = f"Extracted {extracted_count}/{discovered_count} products, {changed_count} changed"
        if discovery.truncated:
            summary += f" (store truncated at {discovered_count} products)"
        update_asset(
            asset_id,
            last_run_at=datetime.utcnow().isoformat(timespec="seconds"),
            last_status="SUCCESS",
            last_message=summary,
            last_product_count=extracted_count,
            last_changed_count=changed_count,
        )
        update_run(
            run_id,
            status="success",
            finished_at=datetime.utcnow().isoformat(timespec="seconds"),
            extracted_count=extracted_count,
            changed_count=changed_count,
            message=summary,
        )
        if changed_count:
            _notify_product_changes(asset, list_product_changes(asset_id, run_id=run_id, limit=10000))
        else:
            _notify_run_finished(asset, first_run=not record_new, extracted=extracted_count, discovered=discovered_count)
        set_state(
            status="idle",
            phase="idle",
            message=f"Completed {asset.get('name') or url}: {extracted_count} products, {changed_count} changed",
            url=url,
        )
        log(f"Completed {kind} for {asset.get('name') or url}: {summary}")
        await ws_manager.broadcast({
            "type": "run_finished",
            "asset_id": asset_id,
            "asset_name": asset.get("name"),
            "run_id": run_id,
            "status": "success",
            "extracted_count": extracted_count,
            "discovered_count": discovered_count,
            "changed_count": changed_count,
        })
        return {"run_id": run_id, "discovered_count": discovered_count, "extracted_count": extracted_count, "changed_count": changed_count}
    except asyncio.CancelledError:
        # Shutdown/redeploy cancels in-flight runs. CancelledError is a
        # BaseException, so the handler below never sees it — without this
        # the Run row would stay 'running' and block the store until it
        # goes stale.
        try:
            update_run(
                run_id,
                status="failed",
                finished_at=datetime.utcnow().isoformat(timespec="seconds"),
                error="Cancelled: server shut down mid-run",
                message="Extraction interrupted",
            )
            update_asset(asset_id, last_status="FAILED", last_message="Interrupted by a server restart")
            set_state(status="idle", phase="idle", message="Interrupted", url=url)
        except Exception as exc:  # never mask the cancellation
            log(f"Could not mark cancelled run {run_id} failed: {exc}", level="WARNING")
        raise
    except Exception as exc:
        update_asset(
            asset_id,
            last_run_at=datetime.utcnow().isoformat(timespec="seconds"),
            last_status="FAILED",
            last_message=str(exc),
        )
        update_run(
            run_id,
            status="failed",
            finished_at=datetime.utcnow().isoformat(timespec="seconds"),
            error=str(exc),
            message="Extraction failed",
        )
        set_state(status="idle", phase="idle", message=f"Failed: {exc}", url=url)
        log(f"{kind.title()} failed for {asset.get('name') or url}: {exc}", level="WARNING")
        _notify_run_failed(asset)
        await ws_manager.broadcast({
            "type": "run_finished",
            "asset_id": asset_id,
            "asset_name": asset.get("name"),
            "run_id": run_id,
            "status": "failed",
            "error": str(exc),
        })
        raise


async def retry_unverified_url(url_id: int) -> dict[str, Any]:
    """Re-attempts extraction for one Unverified row — used by the per-row
    Retry button and by retry-all. A lot of what lands in Unverified (rate
    limits, a slow page timeout) is transient and just needed another try,
    not a permanent "this page can't be extracted" verdict."""
    from backend.db import get_unverified_url, delete_unverified_url

    row = get_unverified_url(url_id)
    if not row:
        raise HTTPException(status_code=404, detail="Unverified URL not found")

    from backend.extractor import NoProductDataError, extract_product, result_has_price
    try:
        try:
            result = await extract_product(row["url"], asset_id=row["asset_id"])
        except NoProductDataError as exc:
            from backend.db import upsert_unverified_url
            upsert_unverified_url(row["asset_id"], row["url"], reason=str(exc))
            return {"ok": True, "status": "still_unverified", "reason": str(exc)}
        if result_has_price(result):
            saved = upsert_product(
                row["asset_id"],
                result,
                source_model=result.get("source_model", "unknown"),
                confidence_flag=int(bool(result.get("confidence_flag"))),
                status="SUCCESS",
            )
            delete_unverified_url(url_id)
            asset_name = (get_asset(row["asset_id"]) or {}).get("name")
            await ws_manager.broadcast({
                "type": "product",
                "asset_id": row["asset_id"],
                "product": product_row(saved, asset_name),
            })
            return {"ok": True, "status": "extracted", "product": product_row(saved)}
        from backend.db import upsert_unverified_url
        upsert_unverified_url(row["asset_id"], row["url"], reason="No price found on page")
        return {"ok": True, "status": "still_unverified", "reason": "No price found on page"}
    except Exception as exc:
        from backend.db import upsert_unverified_url
        upsert_unverified_url(row["asset_id"], row["url"], reason=str(exc))
        return {"ok": True, "status": "still_unverified", "reason": str(exc)}


@app.on_event("startup")
async def startup_event() -> None:
    init_db()
    init_module2_store()
    stale = fail_stale_runs()
    if stale:
        log(f"Marked {stale} interrupted extraction run(s) as failed", level="WARNING")
    log("Application startup complete")

@app.on_event("shutdown")
async def shutdown_event() -> None:
    for task in list(BACKGROUND_TASKS):
        task.cancel()
    if BACKGROUND_TASKS:
        await asyncio.gather(*BACKGROUND_TASKS, return_exceptions=True)
    log("Application shutdown complete")


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"ok": True, "status": "healthy"}


@app.get("/api/health")
async def api_health() -> dict[str, Any]:
    return await health()


@main_api_router.get("/api/health/browser")
async def api_health_browser() -> dict[str, Any]:
    """Launches a real browser and renders one page, end to end. Meant to be
    hit once by hand right after deploying to a new host — in particular an
    ARM64 (e.g. Oracle Ampere A1) box, which is a different Chromium binary
    than whatever this was last verified on — not polled automatically
    (unlike /health, deliberately not wired into any uptime check, since
    launching a browser on every poll would defeat the point of capping
    render concurrency)."""
    from backend.extractor import check_browser_health
    return await check_browser_health()


@app.get("/")
async def root() -> Response:
    index = FRONTEND_DIR / "index.html"
    if index.exists():
        return Response(index.read_text(encoding="utf-8"), media_type="text/html")
    return PlainTextResponse("ArcAgent backend is running")


@main_api_router.get("/api/status")
async def api_status() -> dict[str, Any]:
    return {"ok": True, **RUN_STATE, "email": get_email_overview()}


@main_api_router.get("/api/logs")
async def api_logs() -> dict[str, Any]:
    return {"ok": True, "logs": LOG_BUFFER[-200:]}


@main_api_router.get("/api/assets")
async def api_assets() -> dict[str, Any]:
    return {"ok": True, "assets": [asset_row(item) for item in list_assets()]}


@main_api_router.post("/api/assets")
async def api_create_asset(payload: AssetCreate) -> dict[str, Any]:
    asset = upsert_asset(
        payload.url,
        name=payload.name,
        active=int(payload.active),
        monitor_enabled=int(payload.monitor_enabled),
    )
    log(f"Asset added: {asset.get('name') or asset.get('url')}")
    if payload.scrape_now:
        schedule_background(run_extraction_for_asset(asset["id"], kind="extract"))
    return {"ok": True, "asset": asset_row(asset)}


@app.websocket("/ws/intelligence")
async def ws_intelligence(websocket: WebSocket, _user: dict = Depends(get_current_user_ws)) -> None:
    await ws_manager.connect(websocket)
    try:
        while True:
            # Clients don't need to send anything; this just detects disconnects.
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        ws_manager.disconnect(websocket)


@main_api_router.patch("/api/assets/{asset_id}")
async def api_update_asset(asset_id: int, payload: AssetUpdate) -> dict[str, Any]:
    asset = update_asset(asset_id, **payload.model_dump(exclude_unset=True))
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    log(f"Asset updated: {asset.get('name') or asset.get('url')}")
    return {"ok": True, "asset": asset_row(asset)}


@main_api_router.delete("/api/assets/{asset_id}")
async def api_delete_asset(asset_id: int) -> dict[str, Any]:
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    delete_asset(asset_id)
    log(f"Asset deleted: {asset.get('name') or asset.get('url')}")
    return {"ok": True}


@main_api_router.get("/api/assets/{asset_id}/unverified")
async def api_asset_unverified(asset_id: int) -> dict[str, Any]:
    from backend.db import list_unverified_urls
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    return {"ok": True, "unverified_urls": list_unverified_urls(asset_id)}

@main_api_router.delete("/api/unverified/{url_id}")
async def api_delete_unverified(url_id: int) -> dict[str, Any]:
    from backend.db import delete_unverified_url
    delete_unverified_url(url_id)
    return {"ok": True}


@main_api_router.post("/api/unverified/{url_id}/retry")
async def api_retry_unverified(url_id: int) -> dict[str, Any]:
    return await retry_unverified_url(url_id)


@main_api_router.post("/api/assets/{asset_id}/unverified/retry-all")
async def api_retry_all_unverified(asset_id: int) -> dict[str, Any]:
    from backend.db import list_unverified_urls
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    rows = list_unverified_urls(asset_id)
    if not rows:
        return {"ok": True, "extracted": 0, "still_unverified": 0}

    from backend.extractor import MAX_CONCURRENT_EXTRACTIONS
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_EXTRACTIONS)

    async def _retry_one(url_id: int) -> str:
        async with semaphore:
            result = await retry_unverified_url(url_id)
            return result["status"]

    statuses = await asyncio.gather(*(_retry_one(row["id"]) for row in rows), return_exceptions=True)
    extracted = sum(1 for s in statuses if s == "extracted")
    still_unverified = len(rows) - extracted
    return {"ok": True, "extracted": extracted, "still_unverified": still_unverified}

@main_api_router.get("/api/assets/{asset_id}/products")
async def api_asset_products(asset_id: int) -> dict[str, Any]:
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    return {"ok": True, "asset": asset_row(asset), "products": [product_row(item) for item in list_products(asset_id)]}


@main_api_router.get("/api/changes")
async def api_product_changes(asset_id: int | None = None, limit: int = 200) -> dict[str, Any]:
    """Detected price/stock/discount/listing changes, newest first, across
    all stores or one (?asset_id=)."""
    from backend.db import list_product_changes
    return {"ok": True, "changes": list_product_changes(asset_id, limit=max(1, min(limit, 1000)))}


@main_api_router.get("/api/products/{product_id}/history")
async def api_product_history(product_id: int) -> dict[str, Any]:
    from backend.db import get_product_history
    return {"ok": True, "history": get_product_history(product_id)}


@main_api_router.delete("/api/assets/{asset_id}/products")
async def api_clear_products(asset_id: int) -> dict[str, Any]:
    from backend.db import clear_products
    count = clear_products(asset_id)
    return {"ok": True, "deleted": count}

@main_api_router.delete("/api/products/{product_id}")
async def api_delete_product(product_id: int) -> dict[str, Any]:
    from backend.db import delete_product
    success = delete_product(product_id)
    if not success:
        raise HTTPException(status_code=404, detail="Product not found")
    return {"ok": True}

@main_api_router.put("/api/products/{product_id}")
async def api_update_product(product_id: int, request: Request) -> dict[str, Any]:
    from backend.db import update_product_manual
    body = await request.json()
    updated = update_product_manual(product_id, body)
    if not updated:
        raise HTTPException(status_code=404, detail="Product not found")
    return {"ok": True, "product": updated}


@main_api_router.get("/api/assets/{asset_id}/runs")
async def api_asset_runs(asset_id: int) -> dict[str, Any]:
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    return {"ok": True, "runs": list_runs(asset_id=asset_id)}


@main_api_router.post("/api/assets/{asset_id}/extract")
async def api_extract_asset(asset_id: int) -> dict[str, Any]:
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    if has_active_run(asset_id):
        raise HTTPException(status_code=409, detail="An extraction is already running for this store")
    schedule_background(run_extraction_for_asset(asset_id, kind="extract"))
    return {"ok": True, "message": "Extraction started"}


@main_api_router.post("/api/assets/{asset_id}/monitor")
async def api_monitor_asset(asset_id: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    enabled = bool((payload or {}).get("enabled", True))
    asset = update_asset(asset_id, monitor_enabled=enabled)
    return {"ok": True, "asset": asset_row(asset)}


@main_api_router.get("/api/assets/{asset_id}/download.csv")
async def api_download_csv(asset_id: int) -> Response:
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    rows = [product_row(item) for item in list_products(asset_id)]
    content = csv_bytes(rows)
    filename = f"{(asset.get('name') or 'asset').replace(' ', '_').lower()}_products.csv"
    return Response(content, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@main_api_router.get("/api/assets/{asset_id}/download_offers.csv")
async def api_download_offers_csv(asset_id: int) -> Response:
    """Full-intelligence export: one row per purchasable option (every
    variant, every subscription/one-time split) instead of one row per
    product, so nothing found on the page is collapsed away."""
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    rows = [product_row(item) for item in list_products(asset_id)]
    content = offers_csv_bytes(rows)
    filename = f"{(asset.get('name') or 'asset').replace(' ', '_').lower()}_offers.csv"
    return Response(content, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def _export_scope(asset_id: int | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    """The stores + products one export covers (one store, or every store
    when asset_id is omitted) and the export's title."""
    from backend.product_export import export_title

    if asset_id is not None:
        asset = get_asset(asset_id)
        if not asset:
            raise HTTPException(status_code=404, detail="Asset not found")
        assets = [asset]
    else:
        assets = list_assets()
    products = [product_row(item) for item in list_products(asset_id)]
    return assets, products, export_title(assets, datetime.utcnow(), all_stores=asset_id is None)


@main_api_router.get("/api/export/products.xlsx")
def api_export_products_xlsx(asset_id: int | None = None) -> Response:
    """Excel workbook of the full catalog: Summary, Products, Variants."""
    from backend.product_export import XLSX_MIME, build_workbook, render_xlsx

    assets, products, title = _export_scope(asset_id)
    content = render_xlsx(build_workbook(assets, products))
    filename = f"{title}.xlsx"
    ascii_name = filename.encode("ascii", "ignore").decode() or "products.xlsx"
    disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{urllib.parse.quote(filename)}"
    return Response(content, media_type=XLSX_MIME, headers={"Content-Disposition": disposition})


@main_api_router.post("/api/export/products/google-sheet")
def api_export_products_google_sheet(asset_id: int | None = None) -> dict[str, Any]:
    """Same workbook as the .xlsx export, created as a new Google Sheet in
    the connected Gmail account's Drive. The link is remembered per store."""
    from backend.product_export import GoogleExportError, build_workbook, create_google_sheet

    assets, products, title = _export_scope(asset_id)
    try:
        sheet = create_google_sheet(title, build_workbook(assets, products))
    except GoogleExportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    created_at = datetime.now(timezone.utc)
    if asset_id is not None:
        update_asset(asset_id, last_sheet_url=sheet["url"], last_sheet_at=created_at)
    log(f"Exported {len(products)} product(s) to Google Sheet '{sheet['title']}'")
    return {"ok": True, **sheet, "created_at": created_at.isoformat(timespec="seconds")}


@main_api_router.post("/api/extract")
async def api_quick_extract(payload: dict[str, Any]) -> dict[str, Any]:
    url = str(payload.get("url") or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="url is required")
    asset = get_asset_by_url(url)
    if not asset:
        asset = upsert_asset(url, name=payload.get("name"))
    schedule_background(run_extraction_for_asset(asset["id"], kind="extract"))
    return {"ok": True, "asset": asset_row(asset), "message": "Extraction started"}


@main_api_router.get("/api/runs/{run_id}")
async def api_run_detail(run_id: str) -> dict[str, Any]:
    run = get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return {"ok": True, "run": run}


app.include_router(main_api_router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=settings.uvicorn_reload, log_config=None)
