from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
import csv
import io
import asyncio
import sys
import subprocess
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.db import (
    list_generic_assets,
    get_generic_asset,
    upsert_generic_asset,
    update_generic_asset,
    list_generic_extracted_items,
    upsert_generic_extracted_item,
)
from backend.logging_utils import get_logger

router = APIRouter(prefix="/api/generic", tags=["generic_scraper"])
logger = get_logger("arcagent.generic_api")

BASE_DIR = Path(__file__).resolve().parent.parent

class GenericAssetCreate(BaseModel):
    name: str | None = None
    url: str
    prompt: str
    active: bool = True
    headers_json: str = "{}"
    js_code: str = ""

class GenericAssetResume(BaseModel):
    prompt: str

_RUNNING_TASKS: dict[int, asyncio.subprocess.Process] = {}
_BACKGROUND_TASKS: set = set()

def _worker_command(*args: str) -> list[str]:
    return [sys.executable, str(BASE_DIR / "generic_worker.py"), *args]

async def _run_worker_json_async(asset_id: int, *args: str, timeout: int = 900) -> Any:
    cmd = _worker_command(*args)
    process = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(BASE_DIR),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _RUNNING_TASKS[asset_id] = process
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        raise RuntimeError(f"Worker timed out after {timeout} seconds")
    finally:
        _RUNNING_TASKS.pop(asset_id, None)

    stdout_str = stdout.decode('utf-8').strip()
    stderr_str = stderr.decode('utf-8').strip()
    
    if process.returncode != 0:
        # Check if we manually killed it (e.g. signal 15 or 9)
        if process.returncode in (-9, -15, 1, 15):
            raise RuntimeError("CANCELED")
        raise RuntimeError(stderr_str or f"Worker failed with exit code {process.returncode}")
        
    if not stdout_str:
        return None
    try:
        return json.loads(stdout_str)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Worker returned invalid JSON: {stdout_str[:500]}") from exc

async def run_generic_extraction(asset_id: int):
    asset = get_generic_asset(asset_id)
    if not asset:
        return
    url = asset["url"]
    headers = asset.get("headers_json", "{}")
    js_code = asset.get("js_code", "")
    logger.info(f"Started generic extraction for {url}")
    update_generic_asset(asset_id, last_status="RUNNING", last_message="Scraping in progress...")
    
    try:
        args = ["extract", "--url", url, "--prompt", asset["prompt"], "--asset-id", str(asset_id)]
        if headers and headers != "{}":
            args.extend(["--headers", headers])
        if js_code:
            args.extend(["--js-code", js_code])
            
        data = await _run_worker_json_async(asset_id, *args, timeout=900)
        
        if data and "extracted_data" in data:
            status = data.get("status", "SUCCESS")
            upsert_generic_extracted_item(asset_id, data["page_url"], data["extracted_data"], status)
            
            if status == "NEEDS_INPUT":
                update_generic_asset(asset_id, last_status="NEEDS_INPUT", last_message=data.get("message", "More info needed"))
                logger.info(f"Generic extraction paused for {url}: NEEDS_INPUT")
            else:
                update_generic_asset(asset_id, last_status="IDLE", last_message="Scrape complete")
                logger.info(f"Completed generic extraction for {url}: Status {status}")
        else:
            update_generic_asset(asset_id, last_status="IDLE", last_message="No usable data")
            logger.warning(f"Generic extraction for {url} returned no usable data")
    except Exception as exc:
        if str(exc) == "CANCELED":
            update_generic_asset(asset_id, last_status="IDLE", last_message="Canceled by user")
            logger.info(f"Generic extraction canceled for {url}")
        else:
            update_generic_asset(asset_id, last_status="IDLE", last_message=f"Failed: {exc}")
            logger.error(f"Generic extraction failed for {url}: {exc}")

@router.get("/assets")
async def get_assets() -> dict[str, Any]:
    return {"ok": True, "assets": list_generic_assets()}

@router.post("/assets")
async def create_asset(payload: GenericAssetCreate) -> dict[str, Any]:
    asset = upsert_generic_asset(
        url=payload.url,
        prompt=payload.prompt,
        name=payload.name,
        active=int(payload.active),
        headers_json=payload.headers_json,
        js_code=payload.js_code,
    )
    return {"ok": True, "asset": asset}

@router.get("/assets/{asset_id}/items")
async def get_items(asset_id: int) -> dict[str, Any]:
    asset = get_generic_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    items = list_generic_extracted_items(asset_id)
    return {"ok": True, "asset": asset, "items": items}

@router.post("/assets/{asset_id}/extract")
async def extract_asset(asset_id: int) -> dict[str, Any]:
    asset = get_generic_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    
    # Run in background
    task = asyncio.create_task(run_generic_extraction(asset_id))
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)
    
    return {"ok": True, "message": "Extraction started"}

@router.post("/assets/{asset_id}/cancel")
async def cancel_extraction(asset_id: int) -> dict[str, Any]:
    process = _RUNNING_TASKS.get(asset_id)
    if process:
        try:
            process.terminate()
        except Exception as e:
            logger.error(f"Failed to terminate process for asset {asset_id}: {e}")
        update_generic_asset(asset_id, last_status="IDLE", last_message="Canceled by user")
        return {"ok": True, "message": "Extraction canceled"}
    return {"ok": False, "message": "No running task found"}

@router.post("/assets/{asset_id}/resume")
async def resume_extraction(asset_id: int, payload: GenericAssetResume) -> dict[str, Any]:
    asset = get_generic_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
        
    upsert_generic_asset(
        url=asset["url"],
        prompt=payload.prompt,
        name=asset["name"],
        active=asset["active"],
        headers_json=asset.get("headers_json", "{}"),
        js_code=asset.get("js_code", ""),
    )
    
    # Restart the extraction with the new prompt
    task = asyncio.create_task(run_generic_extraction(asset_id))
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)
    return {"ok": True, "message": "Extraction resumed"}

@router.get("/assets/{asset_id}/download.csv")
async def download_csv(asset_id: int) -> Response:
    asset = get_generic_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    items = list_generic_extracted_items(asset_id)
    
    # Collect all unique keys from extracted_data
    all_keys = set()
    rows = []
    
    for item in items:
        extracted = item.get("extracted_data", {})
        if isinstance(extracted, list):
            for row_data in extracted:
                if isinstance(row_data, dict):
                    all_keys.update(row_data.keys())
                    rows.append(row_data)
        elif isinstance(extracted, dict):
            all_keys.update(extracted.keys())
            rows.append(extracted)

    columns = sorted(list(all_keys))
    buffer = io.StringIO()
    
    if columns:
        writer = csv.DictWriter(buffer, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key) for key in columns})
            
    content = buffer.getvalue().encode("utf-8")
    filename = f"{(asset.get('name') or 'generic_asset').replace(' ', '_').lower()}_data.csv"
    return Response(content, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{filename}"'})
