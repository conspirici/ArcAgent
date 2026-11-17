"""Competitor Intelligence orchestration: one store's discover → extract →
diff → delist run, unverified-URL retries, and the notifications they raise."""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime
from typing import Any

from fastapi import HTTPException

from backend.app.core.runtime import log, publish_event, set_state
from backend.app.modules.intelligence.formatting import product_row
from backend.app.modules.intelligence.repository import (
    create_run,
    get_asset,
    has_active_run,
    touch_run,
    update_asset,
    update_run,
    upsert_product,
)


def _notify_product_changes(asset: dict[str, Any], changes: list[dict[str, Any]]) -> None:
    """One in-app notification per run that found changes, e.g.
    "Allbirds: 3 price changes, 1 out of stock"."""
    from backend.app.modules.notifications.service import create_notification
    from backend.app.modules.intelligence.changes import summarize_counts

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
    from backend.app.modules.notifications.service import create_notification

    store = asset.get("name") or asset.get("url")
    if first_run:
        title = f"{store}: first scrape done"
        message = f"Saved {extracted} of {discovered} products. Future runs will report price and stock changes."
    else:
        title = f"{store}: no changes"
        message = f"Checked {extracted} of {discovered} products. Prices and stock are the same as last time."
    create_notification(title=title, message=message, type="SCRAPE_COMPLETE", action_url="/intelligence")


def _notify_run_failed(asset: dict[str, Any]) -> None:
    from backend.app.modules.notifications.service import create_notification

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
    publish_event({
        "type": "run_started",
        "asset_id": asset_id,
        "asset_name": asset.get("name"),
        "run_id": run_id,
    })
    try:
        from backend.app.modules.intelligence.extractor import (
            MAX_CONCURRENT_EXTRACTIONS, NoProductDataError, SharedCrawler, discover_products, extract_product, result_has_price,
        )
        from backend.app.modules.intelligence.repository import (
            delete_unverified_for_url,
            list_product_changes,
            purge_priceless_product,
            reconcile_missing_products,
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
        publish_event({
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
                publish_event({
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
                publish_event({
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
        publish_event({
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
        publish_event({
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
    from backend.app.modules.intelligence.repository import get_unverified_url, delete_unverified_url

    row = get_unverified_url(url_id)
    if not row:
        raise HTTPException(status_code=404, detail="Unverified URL not found")

    from backend.app.modules.intelligence.extractor import NoProductDataError, extract_product, result_has_price
    try:
        try:
            result = await extract_product(row["url"], asset_id=row["asset_id"])
        except NoProductDataError as exc:
            from backend.app.modules.intelligence.repository import upsert_unverified_url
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
            publish_event({
                "type": "product",
                "asset_id": row["asset_id"],
                "product": product_row(saved, asset_name),
            })
            return {"ok": True, "status": "extracted", "product": product_row(saved)}
        from backend.app.modules.intelligence.repository import upsert_unverified_url
        upsert_unverified_url(row["asset_id"], row["url"], reason="No price found on page")
        return {"ok": True, "status": "still_unverified", "reason": "No price found on page"}
    except Exception as exc:
        from backend.app.modules.intelligence.repository import upsert_unverified_url
        upsert_unverified_url(row["asset_id"], row["url"], reason=str(exc))
        return {"ok": True, "status": "still_unverified", "reason": str(exc)}


async def retry_all_unverified_urls(asset_id: int) -> dict[str, Any]:
    """Retries every Unverified URL of one store, MAX_CONCURRENT_EXTRACTIONS
    at a time. Runs on the browser worker (intelligence.retry_all_unverified)."""
    from backend.app.modules.intelligence.extractor import MAX_CONCURRENT_EXTRACTIONS
    from backend.app.modules.intelligence.repository import list_unverified_urls

    rows = list_unverified_urls(asset_id)
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_EXTRACTIONS)

    async def _retry_one(url_id: int) -> str:
        async with semaphore:
            result = await retry_unverified_url(url_id)
            return result["status"]

    statuses = await asyncio.gather(*(_retry_one(row["id"]) for row in rows), return_exceptions=True)
    extracted = sum(1 for s in statuses if s == "extracted")
    summary = {"ok": True, "extracted": extracted, "still_unverified": len(rows) - extracted}
    log(f"Retried {len(rows)} unverified URL(s) for asset {asset_id}: {extracted} extracted")
    publish_event({"type": "retry_all_finished", "asset_id": asset_id, **summary})
    return summary
