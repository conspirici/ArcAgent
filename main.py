from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel

from backend.logging_utils import configure_logging, get_logger
from backend.settings import settings
from backend.module2_api import router as module2_router
from backend.module2_store import get_email_overview, init_module2_store
from backend.db import (
    create_run,
    delete_asset,
    delete_products_not_in,
    get_asset,
    get_asset_by_url,
    get_run,
    init_db,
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

DEFAULT_ASSETS = [
    {"name": "Viviscal", "url": "https://www.viviscal.com", "active": 1, "monitor_enabled": 1},
    {"name": "Olaplex", "url": "https://www.olaplex.com", "active": 1, "monitor_enabled": 1},
]

app = FastAPI(title="ArcAgent", version="1.0.0")
app.include_router(module2_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

scheduler = BackgroundScheduler()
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


def _worker_command(*args: str) -> list[str]:
    return [sys.executable, str(BASE_DIR / "worker.py"), *args]


def _run_worker_json(*args: str, timeout: int = 900) -> Any:
    completed = subprocess.run(
        _worker_command(*args),
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if completed.returncode != 0:
        stderr = (completed.stderr or completed.stdout or "").strip()
        raise RuntimeError(stderr or f"Worker failed with exit code {completed.returncode}")
    output = (completed.stdout or "").strip()
    if not output:
        return None
    try:
        return json.loads(output)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Worker returned invalid JSON: {output[:500]}") from exc


def discover_product_urls(site_url: str) -> list[str]:
    payload = _run_worker_json("discover", "--url", site_url, timeout=900)
    if isinstance(payload, dict) and isinstance(payload.get("product_urls"), list):
        return [str(item) for item in payload["product_urls"] if item]
    if isinstance(payload, list):
        return [str(item) for item in payload if item]
    return []


def extract_product_via_worker(product_url: str, model: str = "llama", asset_id: int | None = None) -> dict[str, Any]:
    args = ["extract", "--url", product_url, "--model", model]
    if asset_id is not None:
        args.extend(["--asset-id", str(asset_id)])
    payload = _run_worker_json(*args, timeout=900)
    if not isinstance(payload, dict):
        raise RuntimeError("Worker did not return an object")
    return payload


def asset_row(asset: dict[str, Any]) -> dict[str, Any]:
    return {
        **asset,
        "active": bool(asset.get("active")),
        "monitor_enabled": bool(asset.get("monitor_enabled")),
    }


def product_row(product: dict[str, Any]) -> dict[str, Any]:
    row = dict(product)
    if isinstance(row.get("image_urls"), list):
        row["image_urls"] = row["image_urls"]
    return row


def csv_bytes(rows: list[dict[str, Any]]) -> bytes:
    columns = [
        "product_name",
        "product_url",
        "description",
        "price",
        "original_price",
        "discounted_price",
        "discount_percent",
        "has_discount",
        "stock_status",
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
        writer.writerow({key: serial.get(key) for key in columns})
    return buffer.getvalue().encode("utf-8")


async def run_extraction_for_asset(asset_id: int, *, kind: str = "extract") -> dict[str, Any]:
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    url = asset["url"]
    run_id = str(uuid.uuid4())
    create_run(run_id, kind, asset_id)
    set_state(
        status="running",
        phase="discovering" if kind == "monitor" else "extracting",
        message=f"Running {kind} for {asset.get('name') or url}",
        asset_id=asset_id,
        asset_name=asset.get("name"),
        url=url,
        run_id=run_id,
    )
    try:
        log(f"{kind.title()} started for {asset.get('name') or url}")
        discovered = await asyncio.to_thread(discover_product_urls, url)
        update_run(run_id, discovered_count=len(discovered), message=f"Discovered {len(discovered)} candidate URLs")
        extracted_count = 0
        changed_count = 0
        seen_urls: list[str] = []
        for index, product_url in enumerate(discovered, start=1):
            set_state(
                phase="extracting",
                message=f"Extracting {index}/{len(discovered)}: {product_url}",
                url=product_url,
            )
            log(f"Extracting product {index}/{len(discovered)} for {asset.get('name') or url}: {product_url}")
            try:
                data = await asyncio.to_thread(extract_product_via_worker, product_url, "llama", asset_id)
                data["product_url"] = product_url
                row_status = str(data.get("status") or "SUCCESS").upper()
                upsert_product(
                    asset_id,
                    data,
                    source_model=data.get("source_model"),
                    confidence_flag=1 if data.get("price") is not None else 0,
                    status=row_status,
                )
                seen_urls.append(product_url)
                extracted_count += 1
                changed_count += 1
            except Exception as product_exc:
                log(f"Product extract failed for {product_url}: {product_exc}", level="WARNING")
                fallback = {
                    "product_name": None,
                    "product_url": product_url,
                    "description": None,
                    "price": None,
                    "original_price": None,
                    "discounted_price": None,
                    "discount_percent": None,
                    "has_discount": False,
                    "stock_status": "unknown",
                    "image_urls": [],
                    "source_model": None,
                    "status": "FAILED",
                }
                upsert_product(
                    asset_id,
                    fallback,
                    source_model=None,
                    confidence_flag=0,
                    status="FAILED",
                )
                seen_urls.append(product_url)
        if seen_urls:
            delete_products_not_in(asset_id, seen_urls)
        update_asset(
            asset_id,
            last_run_at=datetime.utcnow().isoformat(timespec="seconds"),
            last_status="SUCCESS",
            last_message=f"{extracted_count} products extracted",
            last_product_count=extracted_count,
            last_changed_count=changed_count,
        )
        update_run(
            run_id,
            status="success",
            finished_at=datetime.utcnow().isoformat(timespec="seconds"),
            extracted_count=extracted_count,
            changed_count=changed_count,
            message=f"Completed with {extracted_count} products",
        )
        set_state(
            status="idle",
            phase="idle",
            message=f"Completed {asset.get('name') or url}: {extracted_count} products",
            url=url,
        )
        log(f"Completed {kind} for {asset.get('name') or url}: {extracted_count} products")
        return {"run_id": run_id, "extracted_count": extracted_count, "changed_count": changed_count}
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
        raise


async def _run_monitor_cycle() -> None:
    assets = [asset_row(item) for item in list_assets()]
    for asset in assets:
        if asset["active"] and asset["monitor_enabled"]:
            try:
                await run_extraction_for_asset(asset["id"], kind="monitor")
            except Exception:
                pass


def schedule_monitor() -> None:
    if scheduler.running:
        return
    scheduler.add_job(
        lambda: asyncio.run(_run_monitor_cycle()),
        CronTrigger(day_of_week=settings.monitor_day, hour=settings.monitor_hour, minute=0),
        id="weekly_monitor",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    log(
        f"Scheduler started for weekly monitor on day {settings.monitor_day} at {settings.monitor_hour:02d}:00"
    )


@app.on_event("startup")
async def startup_event() -> None:
    init_db(DEFAULT_ASSETS)
    init_module2_store()
    schedule_monitor()
    log("Application startup complete")


@app.on_event("shutdown")
async def shutdown_event() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
    for task in list(BACKGROUND_TASKS):
        task.cancel()
    if BACKGROUND_TASKS:
        await asyncio.gather(*BACKGROUND_TASKS, return_exceptions=True)
    log("Application shutdown complete")


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"ok": True, "status": "healthy", "scheduler_running": scheduler.running}


@app.get("/api/health")
async def api_health() -> dict[str, Any]:
    return await health()


@app.get("/")
async def root() -> Response:
    index = FRONTEND_DIR / "index.html"
    if index.exists():
        return Response(index.read_text(encoding="utf-8"), media_type="text/html")
    return PlainTextResponse("ArcAgent backend is running")


@app.get("/api/status")
async def api_status() -> dict[str, Any]:
    return {"ok": True, **RUN_STATE, "email": get_email_overview()}


@app.get("/api/logs")
async def api_logs() -> dict[str, Any]:
    return {"ok": True, "logs": LOG_BUFFER[-200:]}


@app.get("/api/assets")
async def api_assets() -> dict[str, Any]:
    return {"ok": True, "assets": [asset_row(item) for item in list_assets()]}


@app.post("/api/assets")
async def api_create_asset(payload: AssetCreate) -> dict[str, Any]:
    asset = upsert_asset(
        payload.url,
        name=payload.name,
        active=int(payload.active),
        monitor_enabled=int(payload.monitor_enabled),
    )
    log(f"Asset added: {asset.get('name') or asset.get('url')}")
    return {"ok": True, "asset": asset_row(asset)}


@app.patch("/api/assets/{asset_id}")
async def api_update_asset(asset_id: int, payload: AssetUpdate) -> dict[str, Any]:
    asset = update_asset(asset_id, **payload.model_dump(exclude_unset=True))
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    log(f"Asset updated: {asset.get('name') or asset.get('url')}")
    return {"ok": True, "asset": asset_row(asset)}


@app.delete("/api/assets/{asset_id}")
async def api_delete_asset(asset_id: int) -> dict[str, Any]:
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    delete_asset(asset_id)
    log(f"Asset deleted: {asset.get('name') or asset.get('url')}")
    return {"ok": True}


@app.get("/api/assets/{asset_id}/products")
async def api_asset_products(asset_id: int) -> dict[str, Any]:
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    return {"ok": True, "asset": asset_row(asset), "products": [product_row(item) for item in list_products(asset_id)]}


@app.get("/api/assets/{asset_id}/runs")
async def api_asset_runs(asset_id: int) -> dict[str, Any]:
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    return {"ok": True, "runs": list_runs(asset_id=asset_id)}


@app.post("/api/assets/{asset_id}/extract")
async def api_extract_asset(asset_id: int) -> dict[str, Any]:
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    schedule_background(run_extraction_for_asset(asset_id, kind="extract"))
    return {"ok": True, "message": "Extraction started"}


@app.post("/api/assets/{asset_id}/monitor")
async def api_monitor_asset(asset_id: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    enabled = bool((payload or {}).get("enabled", True))
    asset = update_asset(asset_id, monitor_enabled=enabled)
    return {"ok": True, "asset": asset_row(asset)}


@app.get("/api/assets/{asset_id}/download.csv")
async def api_download_csv(asset_id: int) -> Response:
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    rows = [product_row(item) for item in list_products(asset_id)]
    content = csv_bytes(rows)
    filename = f"{(asset.get('name') or 'asset').replace(' ', '_').lower()}_products.csv"
    return Response(content, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.post("/api/extract")
async def api_quick_extract(payload: dict[str, Any]) -> dict[str, Any]:
    url = str(payload.get("url") or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="url is required")
    asset = get_asset_by_url(url)
    if not asset:
        asset = upsert_asset(url, name=payload.get("name"))
    schedule_background(run_extraction_for_asset(asset["id"], kind="extract"))
    return {"ok": True, "asset": asset_row(asset), "message": "Extraction started"}


@app.get("/api/runs/{run_id}")
async def api_run_detail(run_id: str) -> dict[str, Any]:
    run = get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return {"ok": True, "run": run}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=settings.uvicorn_reload, log_config=None)


