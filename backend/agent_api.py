from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
import asyncio
import sys
import subprocess
import json
from pathlib import Path
from typing import Any

from backend.db import (
    list_autonomous_agents,
    get_autonomous_agent,
    upsert_autonomous_agent,
    update_autonomous_agent,
    list_agent_extracted_items,
    upsert_agent_extracted_item,
)
from backend.logging_utils import get_logger

router = APIRouter(prefix="/api/agents", tags=["autonomous_agents"])
logger = get_logger("arcagent.agent_api")

BASE_DIR = Path(__file__).resolve().parent.parent

class AgentCreate(BaseModel):
    name: str | None = None
    url: str
    prompt: str
    active: bool = True
    headers_json: str = "{}"

class AgentResume(BaseModel):
    prompt: str

_RUNNING_TASKS: dict[int, asyncio.subprocess.Process] = {}
_BACKGROUND_TASKS: set = set()

def _worker_command(*args: str) -> list[str]:
    return [sys.executable, str(BASE_DIR / "agent_worker.py"), *args]

async def _run_worker_json_async(agent_id: int, *args: str, timeout: int = 900) -> Any:
    cmd = _worker_command(*args)
    process = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(BASE_DIR),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _RUNNING_TASKS[agent_id] = process
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        raise RuntimeError(f"Worker timed out after {timeout} seconds")
    finally:
        _RUNNING_TASKS.pop(agent_id, None)

    stdout_str = stdout.decode('utf-8').strip()
    stderr_str = stderr.decode('utf-8').strip()
    
    if process.returncode != 0:
        if process.returncode in (-9, -15, 1, 15):
            raise RuntimeError("CANCELED")
        raise RuntimeError(stderr_str or f"Worker failed with exit code {process.returncode}")
        
    if not stdout_str:
        return None
    
    # We might have multiple print statements, but the last one should be the final result JSON
    try:
        # Find the last valid JSON line
        lines = [line for line in stdout_str.split('\n') if line.strip().startswith('{')]
        if lines:
            return json.loads(lines[-1])
        return json.loads(stdout_str)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Worker returned invalid JSON: {stdout_str[:500]}") from exc

async def run_agent_extraction(agent_id: int):
    agent = get_autonomous_agent(agent_id)
    if not agent:
        return
    url = agent["url"]
    headers = agent.get("headers_json", "{}")
    logger.info(f"Started autonomous agent for {url}")
    update_autonomous_agent(agent_id, last_status="RUNNING", last_message="Agent loop running...")
    
    try:
        args = ["--url", url, "--prompt", agent["prompt"], "--asset-id", str(agent_id)]
        if headers and headers != "{}":
            args.extend(["--headers", headers])
            
        data = await _run_worker_json_async(agent_id, *args, timeout=900)
        
        if data:
            status = data.get("status", "SUCCESS")
            if "extracted_data" in data and data["extracted_data"]:
                upsert_agent_extracted_item(agent_id, data.get("page_url", url), data["extracted_data"])
            
            if status == "FAILED":
                update_autonomous_agent(agent_id, last_status="FAILED", last_message=data.get("message", "Agent failed to find data"))
                logger.warning(f"Agent for {url} failed: {data.get('message')}")
            else:
                update_autonomous_agent(agent_id, last_status="IDLE", last_message="Goal achieved")
                logger.info(f"Completed agent for {url}: Status {status}")
        else:
            update_autonomous_agent(agent_id, last_status="IDLE", last_message="No usable data")
            logger.warning(f"Agent for {url} returned no usable data")
    except Exception as exc:
        if str(exc) == "CANCELED":
            update_autonomous_agent(agent_id, last_status="IDLE", last_message="Canceled by user")
            logger.info(f"Agent canceled for {url}")
        else:
            update_autonomous_agent(agent_id, last_status="FAILED", last_message=f"Failed: {exc}")
            logger.error(f"Agent failed for {url}: {exc}")

@router.get("/")
async def get_agents() -> dict[str, Any]:
    return {"ok": True, "agents": list_autonomous_agents()}

@router.post("/")
async def create_agent(payload: AgentCreate) -> dict[str, Any]:
    agent = upsert_autonomous_agent(
        url=payload.url,
        prompt=payload.prompt,
        name=payload.name,
        active=int(payload.active),
        headers_json=payload.headers_json,
    )
    return {"ok": True, "agent": agent}

@router.get("/{agent_id}/items")
async def get_items(agent_id: int) -> dict[str, Any]:
    agent = get_autonomous_agent(agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    items = list_agent_extracted_items(agent_id)
    return {"ok": True, "agent": agent, "items": items}

@router.post("/{agent_id}/run")
async def extract_agent(agent_id: int) -> dict[str, Any]:
    agent = get_autonomous_agent(agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    # Run in background
    task = asyncio.create_task(run_agent_extraction(agent_id))
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)
    
    return {"ok": True, "message": "Agent started"}

@router.post("/{agent_id}/cancel")
async def cancel_agent(agent_id: int) -> dict[str, Any]:
    process = _RUNNING_TASKS.get(agent_id)
    if process:
        try:
            process.terminate()
        except Exception as e:
            logger.error(f"Failed to terminate agent {agent_id}: {e}")
        update_autonomous_agent(agent_id, last_status="IDLE", last_message="Canceled by user")
        return {"ok": True, "message": "Agent canceled"}
    return {"ok": False, "message": "No running task found"}

@router.post("/{agent_id}/resume")
async def resume_agent(agent_id: int, payload: AgentResume) -> dict[str, Any]:
    agent = get_autonomous_agent(agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
        
    upsert_autonomous_agent(
        url=agent["url"],
        prompt=payload.prompt,
        name=agent["name"],
        active=agent["active"],
        headers_json=agent.get("headers_json", "{}"),
    )
    
    # Restart the extraction with the new prompt
    task = asyncio.create_task(run_agent_extraction(agent_id))
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)
    return {"ok": True, "message": "Agent restarted with new prompt"}

@router.get("/{agent_id}/download.csv")
async def download_csv(agent_id: int) -> Response:
    agent = get_autonomous_agent(agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    items = list_agent_extracted_items(agent_id)
    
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
            
    if not all_keys:
        return Response(content="", media_type="text/csv")
        
    import csv
    import io
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=list(all_keys))
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
        
    csv_content = output.getvalue()
    
    headers = {
        "Content-Disposition": f"attachment; filename=agent_{agent_id}_data.csv",
        "Content-Type": "text/csv",
    }
    return Response(content=csv_content, headers=headers)
