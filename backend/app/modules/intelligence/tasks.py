"""Celery tasks for Competitor Intelligence. All of them can launch a real
browser, so they are routed to the dedicated `browser` queue (see
core/celery_app.py), which only the Playwright-equipped worker consumes. The
API image never imports crawl4ai/Playwright.

Each task drives the asyncio extraction pipeline with asyncio.run(); the
pipeline bounds its own concurrency (MAX_CONCURRENT_EXTRACTIONS products in
flight, MAX_CONCURRENT_RENDERS browsers via the Redis render gate).
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from backend.app.core.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="intelligence.extract_asset")
def extract_asset(asset_id: int, kind: str = "extract") -> dict[str, Any]:
    from backend.app.modules.intelligence.service import run_extraction_for_asset

    return asyncio.run(run_extraction_for_asset(asset_id, kind=kind))


@celery_app.task(name="intelligence.retry_unverified")
def retry_unverified(url_id: int) -> dict[str, Any]:
    from backend.app.modules.intelligence.service import retry_unverified_url

    return asyncio.run(retry_unverified_url(url_id))


@celery_app.task(name="intelligence.retry_all_unverified")
def retry_all_unverified(asset_id: int) -> dict[str, Any]:
    from backend.app.modules.intelligence.service import retry_all_unverified_urls

    return asyncio.run(retry_all_unverified_urls(asset_id))


@celery_app.task(name="intelligence.browser_health")
def browser_health() -> dict[str, Any]:
    from backend.app.modules.intelligence.extractor import check_browser_health

    return asyncio.run(check_browser_health())


@celery_app.task(name="intelligence.weekly_product_monitor")
def run_weekly_product_monitor() -> None:
    """Weekly monitor of all enabled assets."""
    from backend.app.modules.intelligence.repository import list_assets
    from backend.app.modules.intelligence.service import run_extraction_for_asset

    logger.info("Running weekly product monitor")
    assets = [a for a in list_assets() if a.get("monitor_enabled")]

    async def _run_all() -> None:
        # Bounds how many *assets* run at once; browser launches are capped
        # separately by the extractor's render gate.
        gate = asyncio.Semaphore(2)

        async def _run_one(asset: dict) -> None:
            async with gate:
                logger.info(f"Starting monitor for asset {asset.get('name') or asset['url']}")
                try:
                    await run_extraction_for_asset(asset["id"], kind="monitor")
                except Exception as exc:
                    logger.error(f"Error monitoring asset {asset['id']}: {exc}")

        await asyncio.gather(*(_run_one(asset) for asset in assets))

    asyncio.run(_run_all())
