"""Module 1 change detection: what changed about a monitored product between
two extraction runs.

Pure functions over plain product dicts (the shape backend/extractor.py
returns and backend/db.py stores), so the rules are testable without a
browser or database. backend/db.py calls diff_product() inside
upsert_product() and persists each result as a ProductChange row.
"""
from __future__ import annotations

from typing import Any, Mapping

CHANGE_TYPES = ("new", "price", "stock", "discount", "variants", "delisted", "relisted")

# Prices are floats parsed from text; anything under half a cent is noise.
_PRICE_EPSILON = 0.005
# A discount depth change smaller than this (in percentage points) isn't reported.
_DISCOUNT_POINTS_EPSILON = 1.0
_KNOWN_STOCK = ("in stock", "out of stock")
_MAX_VARIANT_DETAILS = 50


def format_money(amount: float | None, currency: str | None) -> str:
    if amount is None:
        return "?"
    return f"{currency} {amount:,.2f}" if currency else f"{amount:,.2f}"


def _change(change_type: str, summary: str, old: Any = None, new: Any = None) -> dict[str, Any]:
    return {"change_type": change_type, "summary": summary, "old_value": old, "new_value": new}


def _price_changed(old: Any, new: Any) -> bool:
    return old is not None and new is not None and abs(float(old) - float(new)) > _PRICE_EPSILON


def new_product_change(product: Mapping[str, Any]) -> dict[str, Any]:
    price = format_money(product.get("price"), product.get("currency"))
    return _change("new", f"New product listed at {price}", None, {"price": product.get("price")})


def delisted_change(product: Mapping[str, Any]) -> dict[str, Any]:
    price = format_money(product.get("price"), product.get("currency"))
    return _change("delisted", f"No longer listed (last seen at {price})", {"price": product.get("price")}, None)


def relisted_change(product: Mapping[str, Any]) -> dict[str, Any]:
    price = format_money(product.get("price"), product.get("currency"))
    return _change("relisted", f"Listed again at {price}", None, {"price": product.get("price")})


def diff_product(old: Mapping[str, Any], new: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Changes from `old` (the stored product) to `new` (this run's result).

    - price: the headline (default-offer) price moved.
    - stock: headline availability flipped between "in stock" and
      "out of stock". Transitions to/from "unknown" are extraction noise,
      not a store change, and are ignored.
    - discount: a sale started, ended, or its depth moved by >= 1 point.
    - variants: per-offer changes on multi-offer products (price moves on
      non-default offers, per-offer stock flips, offers added/removed),
      rolled into one event with the details in new_value.
    """
    changes: list[dict[str, Any]] = []
    currency = new.get("currency") or old.get("currency")

    old_price, new_price = old.get("price"), new.get("price")
    if _price_changed(old_price, new_price):
        pct = (new_price - old_price) / old_price * 100 if old_price else 0.0
        changes.append(_change(
            "price",
            f"Price {format_money(old_price, currency)} → {format_money(new_price, currency)} ({pct:+.1f}%)",
            {"price": old_price}, {"price": new_price},
        ))

    old_stock, new_stock = old.get("stock_status"), new.get("stock_status")
    if old_stock != new_stock and old_stock in _KNOWN_STOCK and new_stock in _KNOWN_STOCK:
        changes.append(_change(
            "stock", "Back in stock" if new_stock == "in stock" else "Out of stock",
            {"stock_status": old_stock}, {"stock_status": new_stock},
        ))

    changes.extend(_diff_discount(old, new, currency))

    variant_change = _diff_offers(old.get("offers") or [], new.get("offers") or [], currency)
    if variant_change:
        changes.append(variant_change)
    return changes


def _diff_discount(old: Mapping[str, Any], new: Mapping[str, Any], currency: str | None) -> list[dict[str, Any]]:
    old_on, new_on = bool(old.get("has_discount")), bool(new.get("has_discount"))
    old_pct, new_pct = old.get("discount_percent") or 0.0, new.get("discount_percent") or 0.0
    old_value = {"has_discount": old_on, "discount_percent": old.get("discount_percent")}
    new_value = {"has_discount": new_on, "discount_percent": new.get("discount_percent")}
    if not old_on and new_on:
        was = format_money(new.get("original_price"), currency)
        now = format_money(new.get("discounted_price"), currency)
        return [_change("discount", f"Sale started: {new_pct:.0f}% off ({was} → {now})", old_value, new_value)]
    if old_on and not new_on:
        return [_change("discount", f"Sale ended (was {old_pct:.0f}% off)", old_value, new_value)]
    if old_on and new_on and abs(new_pct - old_pct) >= _DISCOUNT_POINTS_EPSILON:
        return [_change("discount", f"Discount {old_pct:.0f}% → {new_pct:.0f}% off", old_value, new_value)]
    return []


def _offers_by_label(offers: list[Any]) -> dict[str, dict[str, Any]]:
    keyed: dict[str, dict[str, Any]] = {}
    for idx, offer in enumerate(offers):
        if not isinstance(offer, dict):
            continue
        key = offer.get("raw_label") or f"option {idx + 1}"
        keyed.setdefault(key, offer)
    return keyed


def _diff_offers(old_offers: list[Any], new_offers: list[Any], currency: str | None) -> dict[str, Any] | None:
    if len(old_offers) <= 1 and len(new_offers) <= 1:
        return None  # single-offer product: the headline events already cover it
    old_by, new_by = _offers_by_label(old_offers), _offers_by_label(new_offers)
    default_label = next((label for label, o in new_by.items() if o.get("is_default")), None)

    details: list[dict[str, Any]] = []
    counts = {"price": 0, "sold out": 0, "restocked": 0, "added": 0, "removed": 0}
    for label, new_offer in new_by.items():
        old_offer = old_by.get(label)
        if old_offer is None:
            counts["added"] += 1
            details.append({"label": label, "field": "added", "old": None, "new": new_offer.get("price")})
            continue
        # The default offer's price is the headline price event already.
        if label != default_label and _price_changed(old_offer.get("price"), new_offer.get("price")):
            counts["price"] += 1
            details.append({"label": label, "field": "price", "old": old_offer.get("price"), "new": new_offer.get("price")})
        old_av, new_av = old_offer.get("availability_raw"), new_offer.get("availability_raw")
        if old_av != new_av and old_av in _KNOWN_STOCK and new_av in _KNOWN_STOCK:
            counts["restocked" if new_av == "in stock" else "sold out"] += 1
            details.append({"label": label, "field": "availability", "old": old_av, "new": new_av})
    for label, old_offer in old_by.items():
        if label not in new_by:
            counts["removed"] += 1
            details.append({"label": label, "field": "removed", "old": old_offer.get("price"), "new": None})

    if not details:
        return None
    parts = []
    if counts["price"]:
        parts.append(f"{counts['price']} price change{'s' if counts['price'] > 1 else ''}")
    for key in ("sold out", "restocked", "added", "removed"):
        if counts[key]:
            parts.append(f"{counts[key]} {key}")
    return _change(
        "variants",
        "Variants: " + ", ".join(parts),
        None,
        {"changes": details[:_MAX_VARIANT_DETAILS], "total": len(details)},
    )


def summarize_counts(changes: list[Mapping[str, Any]]) -> str:
    """"3 price changes, 1 out of stock, 2 new" — for notifications/digest."""
    buckets: dict[str, int] = {}
    for change in changes:
        change_type = change.get("change_type")
        if change_type == "stock":
            key = "back in stock" if (change.get("new_value") or {}).get("stock_status") == "in stock" else "out of stock"
        elif change_type == "discount":
            key = "discount changes"
        elif change_type == "variants":
            key = "variant changes"
        elif change_type == "price":
            key = "price changes"
        else:
            key = change_type
        buckets[key] = buckets.get(key, 0) + 1
    order = ["price changes", "out of stock", "back in stock", "discount changes", "variant changes", "new", "delisted", "relisted"]
    return ", ".join(f"{buckets[k]} {k}" for k in order if k in buckets)
