"""Response shaping and CSV exports for assets/products."""
from __future__ import annotations

import csv
import io
from typing import Any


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
