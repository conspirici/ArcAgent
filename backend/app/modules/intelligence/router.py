"""Competitor Intelligence (Module 1) HTTP + WebSocket routes."""
from __future__ import annotations

import urllib.parse
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, WebSocket, WebSocketDisconnect
from celery.exceptions import TimeoutError as CeleryTimeoutError
from fastapi.responses import Response

from backend.app.core.auth import get_current_user_ws
from backend.app.core.runtime import log, ws_manager
from backend.app.modules.intelligence import tasks as intelligence_tasks
from backend.app.modules.intelligence.formatting import asset_row, csv_bytes, offers_csv_bytes, product_row
from backend.app.modules.intelligence.repository import (
    delete_asset,
    get_asset,
    get_asset_by_url,
    get_run,
    has_active_run,
    list_assets,
    list_products,
    list_runs,
    update_asset,
    upsert_asset,
)
from backend.app.modules.intelligence.schemas import AssetCreate, AssetUpdate

# Under Cloudflare's 100 s proxy timeout, with margin.
RETRY_WAIT_SECONDS = 85

# Mounted behind Firebase auth in backend.app.main.
router = APIRouter(tags=["intelligence"])
# WebSocket auth is done by get_current_user_ws (token in the query string).
ws_router = APIRouter(tags=["intelligence"])


@ws_router.websocket("/ws/intelligence")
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


@router.get("/api/assets")
def api_assets() -> dict[str, Any]:
    return {"ok": True, "assets": [asset_row(item) for item in list_assets()]}


@router.post("/api/assets")
def api_create_asset(payload: AssetCreate) -> dict[str, Any]:
    asset = upsert_asset(
        payload.url,
        name=payload.name,
        active=int(payload.active),
        monitor_enabled=int(payload.monitor_enabled),
    )
    log(f"Asset added: {asset.get('name') or asset.get('url')}")
    if payload.scrape_now:
        intelligence_tasks.extract_asset.delay(asset["id"], "extract")
    return {"ok": True, "asset": asset_row(asset)}


@router.patch("/api/assets/{asset_id}")
def api_update_asset(asset_id: int, payload: AssetUpdate) -> dict[str, Any]:
    asset = update_asset(asset_id, **payload.model_dump(exclude_unset=True))
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    log(f"Asset updated: {asset.get('name') or asset.get('url')}")
    return {"ok": True, "asset": asset_row(asset)}


@router.delete("/api/assets/{asset_id}")
def api_delete_asset(asset_id: int) -> dict[str, Any]:
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    delete_asset(asset_id)
    log(f"Asset deleted: {asset.get('name') or asset.get('url')}")
    return {"ok": True}


@router.get("/api/assets/{asset_id}/unverified")
def api_asset_unverified(asset_id: int) -> dict[str, Any]:
    from backend.app.modules.intelligence.repository import list_unverified_urls
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    return {"ok": True, "unverified_urls": list_unverified_urls(asset_id)}

@router.delete("/api/unverified/{url_id}")
def api_delete_unverified(url_id: int) -> dict[str, Any]:
    from backend.app.modules.intelligence.repository import delete_unverified_url
    delete_unverified_url(url_id)
    return {"ok": True}


@router.post("/api/unverified/{url_id}/retry")
def api_retry_unverified(url_id: int) -> dict[str, Any]:
    """Retries one Unverified URL on the browser worker and waits for the
    verdict — but only up to RETRY_WAIT_SECONDS, safely under Cloudflare's
    100 s proxy timeout. A slower retry keeps running; its product (if any)
    still reaches the page over /ws/intelligence."""
    from backend.app.modules.intelligence.repository import get_unverified_url

    if not get_unverified_url(url_id):
        raise HTTPException(status_code=404, detail="Unverified URL not found")
    result = intelligence_tasks.retry_unverified.delay(url_id)
    try:
        return result.get(timeout=RETRY_WAIT_SECONDS)
    except CeleryTimeoutError:
        return {"ok": True, "status": "queued"}


@router.post("/api/assets/{asset_id}/unverified/retry-all")
def api_retry_all_unverified(asset_id: int) -> dict[str, Any]:
    """Queues a retry of every Unverified URL for the store and returns at
    once (a big store can take minutes); results stream over the WebSocket."""
    from backend.app.modules.intelligence.repository import list_unverified_urls

    if not get_asset(asset_id):
        raise HTTPException(status_code=404, detail="Asset not found")
    count = len(list_unverified_urls(asset_id))
    if count:
        intelligence_tasks.retry_all_unverified.delay(asset_id)
    return {"ok": True, "queued": count}


@router.get("/api/assets/{asset_id}/products")
def api_asset_products(asset_id: int) -> dict[str, Any]:
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    return {"ok": True, "asset": asset_row(asset), "products": [product_row(item) for item in list_products(asset_id)]}


@router.get("/api/changes")
def api_product_changes(asset_id: int | None = None, limit: int = 200) -> dict[str, Any]:
    """Detected price/stock/discount/listing changes, newest first, across
    all stores or one (?asset_id=)."""
    from backend.app.modules.intelligence.repository import list_product_changes
    return {"ok": True, "changes": list_product_changes(asset_id, limit=max(1, min(limit, 1000)))}


@router.get("/api/products/{product_id}/history")
def api_product_history(product_id: int) -> dict[str, Any]:
    from backend.app.modules.intelligence.repository import get_product_history
    return {"ok": True, "history": get_product_history(product_id)}


@router.delete("/api/assets/{asset_id}/products")
def api_clear_products(asset_id: int) -> dict[str, Any]:
    from backend.app.modules.intelligence.repository import clear_products
    count = clear_products(asset_id)
    return {"ok": True, "deleted": count}

@router.delete("/api/products/{product_id}")
def api_delete_product(product_id: int) -> dict[str, Any]:
    from backend.app.modules.intelligence.repository import delete_product
    success = delete_product(product_id)
    if not success:
        raise HTTPException(status_code=404, detail="Product not found")
    return {"ok": True}

@router.put("/api/products/{product_id}")
def api_update_product(product_id: int, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    from backend.app.modules.intelligence.repository import update_product_manual
    updated = update_product_manual(product_id, body)
    if not updated:
        raise HTTPException(status_code=404, detail="Product not found")
    return {"ok": True, "product": updated}


@router.get("/api/assets/{asset_id}/runs")
def api_asset_runs(asset_id: int) -> dict[str, Any]:
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    return {"ok": True, "runs": list_runs(asset_id=asset_id)}


@router.post("/api/assets/{asset_id}/extract")
def api_extract_asset(asset_id: int) -> dict[str, Any]:
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    if has_active_run(asset_id):
        raise HTTPException(status_code=409, detail="An extraction is already running for this store")
    intelligence_tasks.extract_asset.delay(asset_id, "extract")
    return {"ok": True, "message": "Extraction started"}


@router.post("/api/assets/{asset_id}/monitor")
def api_monitor_asset(asset_id: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    enabled = bool((payload or {}).get("enabled", True))
    asset = update_asset(asset_id, monitor_enabled=enabled)
    return {"ok": True, "asset": asset_row(asset)}


@router.get("/api/assets/{asset_id}/download.csv")
def api_download_csv(asset_id: int) -> Response:
    asset = get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    rows = [product_row(item) for item in list_products(asset_id)]
    content = csv_bytes(rows)
    filename = f"{(asset.get('name') or 'asset').replace(' ', '_').lower()}_products.csv"
    return Response(content, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/api/assets/{asset_id}/download_offers.csv")
def api_download_offers_csv(asset_id: int) -> Response:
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
    from backend.app.modules.intelligence.export import export_title

    if asset_id is not None:
        asset = get_asset(asset_id)
        if not asset:
            raise HTTPException(status_code=404, detail="Asset not found")
        assets = [asset]
    else:
        assets = list_assets()
    products = [product_row(item) for item in list_products(asset_id)]
    return assets, products, export_title(assets, datetime.utcnow(), all_stores=asset_id is None)


@router.get("/api/export/products.xlsx")
def api_export_products_xlsx(asset_id: int | None = None) -> Response:
    """Excel workbook of the full catalog: Summary, Products, Variants."""
    from backend.app.modules.intelligence.export import XLSX_MIME, build_workbook, render_xlsx

    assets, products, title = _export_scope(asset_id)
    content = render_xlsx(build_workbook(assets, products))
    filename = f"{title}.xlsx"
    ascii_name = filename.encode("ascii", "ignore").decode() or "products.xlsx"
    disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{urllib.parse.quote(filename)}"
    return Response(content, media_type=XLSX_MIME, headers={"Content-Disposition": disposition})


@router.post("/api/export/products/google-sheet")
def api_export_products_google_sheet(asset_id: int | None = None) -> dict[str, Any]:
    """Same workbook as the .xlsx export, created as a new Google Sheet in
    the connected Gmail account's Drive. The link is remembered per store."""
    from backend.app.modules.intelligence.export import GoogleExportError, build_workbook, create_google_sheet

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


@router.post("/api/extract")
def api_quick_extract(payload: dict[str, Any]) -> dict[str, Any]:
    url = str(payload.get("url") or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="url is required")
    asset = get_asset_by_url(url)
    if not asset:
        asset = upsert_asset(url, name=payload.get("name"))
    intelligence_tasks.extract_asset.delay(asset["id"], "extract")
    return {"ok": True, "asset": asset_row(asset), "message": "Extraction started"}


@router.get("/api/runs/{run_id}")
def api_run_detail(run_id: str) -> dict[str, Any]:
    run = get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return {"ok": True, "run": run}
