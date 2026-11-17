"""
product_export.py
Module 1 export: turns one store's (or every store's) scraped catalog into a
three-sheet workbook — Summary (one row per store), Products (one row per
product) and Variants (one row per purchasable option) — and renders it as
.xlsx bytes. The Google Sheets export uploads those same bytes through the
Drive API with conversion to a native Sheet, so both exports share one
layout and one code path (and need no extra API enabled beyond the Drive
access Module 6 already uses).

build_workbook() is pure (no DB, no network) so its column rules are
unit-testable; render_xlsx() and create_google_sheet() are the I/O edges.
"""
from __future__ import annotations

import io
import logging
import re
import statistics
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
GOOGLE_SHEET_MIME = "application/vnd.google-apps.spreadsheet"
DRIVE_FOLDER_MIME = "application/vnd.google-apps.folder"
# Every Sheet this creates lands in one Drive folder, so dozens of dated
# exports don't scatter across the connected account's Drive root.
DRIVE_EXPORT_FOLDER = "ArcAgent - Competitor Exports"

EXCEL_CELL_LIMIT = 32_000  # Excel's hard cap is 32,767 characters per cell

SOURCE_LABELS = {
    "shopify-json": "Shopify catalog",
    "json-ld": "Structured data (JSON-LD)",
}

# Column kinds: text | link (value is (label, url)) | url | money | percent
# (value in percent units, e.g. 23.5) | int | datetime | image (Google only).


@dataclass
class Column:
    header: str
    width: int
    kind: str = "text"


@dataclass
class Sheet:
    title: str
    columns: list[Column]
    rows: list[list[Any]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Naming
# ---------------------------------------------------------------------------

def _clean_name(value: str) -> str:
    value = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", value or "")
    return re.sub(r"\s+", " ", value).strip()[:80]


def export_title(assets: list[dict[str, Any]], exported_at: datetime, all_stores: bool) -> str:
    """e.g. "Allbirds - Competitor Products - 2026-09-26": store first so a
    folder full of exports sorts and scans by store, then by date."""
    if all_stores:
        scope = "All Stores"
    else:
        asset = assets[0] if assets else {}
        scope = _clean_name(asset.get("name") or "") or _clean_name(_host(asset.get("url"))) or "Store"
    return f"{scope} - Competitor Products - {exported_at.strftime('%Y-%m-%d')}"


def _host(url: str | None) -> str:
    from urllib.parse import urlparse

    host = urlparse(url or "").netloc
    return host[4:] if host.startswith("www.") else host


# ---------------------------------------------------------------------------
# Building (pure)
# ---------------------------------------------------------------------------

def _stock_label(value: str | None) -> str:
    return {"in stock": "In stock", "out of stock": "Out of stock"}.get((value or "").lower(), "Unknown")


def _parse_dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text[:EXCEL_CELL_LIMIT] or None


def _offers(product: dict[str, Any]) -> list[dict[str, Any]]:
    return [o for o in product.get("offers") or [] if isinstance(o, dict) and o.get("price") is not None]


def _offer_discount(offer: dict[str, Any]) -> float | None:
    was, now = offer.get("compare_at_price"), offer.get("price")
    if was and now is not None and was > now:
        return round((was - now) / was * 100, 1)
    return None


def _yes_no(flag: bool) -> str:
    return "Yes" if flag else "No"


SUMMARY_COLUMNS = [
    Column("Store", 24),
    Column("Website", 30, "link"),
    Column("Listed Products", 14, "int"),
    Column("In Stock", 10, "int"),
    Column("Out of Stock", 12, "int"),
    Column("Stock Unknown", 13, "int"),
    Column("On Sale", 10, "int"),
    Column("Share On Sale", 13, "percent"),
    Column("Avg Discount", 13, "percent"),
    Column("Deepest Discount", 16, "percent"),
    Column("Lowest Price", 13, "money"),
    Column("Median Price", 13, "money"),
    Column("Highest Price", 13, "money"),
    Column("Currency", 10),
    Column("Delisted", 10, "int"),
    Column("Last Scraped (UTC)", 19, "datetime"),
]

PRODUCT_COLUMNS = [
    Column("Image", 10, "image"),
    Column("Store", 18),
    Column("Product", 42, "link"),
    Column("Listing", 10),
    Column("Stock", 13),
    Column("Price", 11, "money"),
    Column("Currency", 10),
    Column("On Sale", 9),
    Column("Original Price", 14, "money"),
    Column("Sale Price", 11, "money"),
    Column("Discount", 10, "percent"),
    Column("Lowest Variant Price", 19, "money"),
    Column("Highest Variant Price", 20, "money"),
    Column("Variants", 9, "int"),
    Column("Variants In Stock", 16, "int"),
    Column("Variants On Sale", 15, "int"),
    Column("Product URL", 40, "url"),
    Column("Main Image URL", 40, "url"),
    Column("Other Image URLs", 40),
    Column("Description", 60),
    Column("Data Source", 22),
    Column("First Seen (UTC)", 17, "datetime"),
    Column("Last Checked (UTC)", 18, "datetime"),
    Column("Delisted Since (UTC)", 19, "datetime"),
]

VARIANT_COLUMNS = [
    Column("Store", 18),
    Column("Product", 42, "link"),
    Column("Variant / Option", 28),
    Column("Default", 9),
    Column("Stock", 13),
    Column("Price", 11, "money"),
    Column("Currency", 10),
    Column("On Sale", 9),
    Column("Original Price", 14, "money"),
    Column("Discount", 10, "percent"),
    Column("Product URL", 40, "url"),
]


def _summary_row(asset: dict[str, Any], products: list[dict[str, Any]]) -> list[Any]:
    listed = [p for p in products if p.get("status") != "DELISTED"]
    stock = Counter(_stock_label(p.get("stock_status")) for p in listed)
    on_sale = [p for p in listed if p.get("has_discount")]
    discounts = [p["discount_percent"] for p in on_sale if p.get("discount_percent")]

    # Price stats only across the store's dominant currency: a median of
    # USD and EUR prices would be meaningless.
    currencies = Counter(p.get("currency") for p in listed if p.get("price") is not None)
    currency = currencies.most_common(1)[0][0] if currencies else None
    prices = [p["price"] for p in listed if p.get("price") is not None and p.get("currency") == currency]
    currency_label = currency or ""
    if len(currencies) > 1:
        currency_label = f"{currency or 'unknown'} (mixed)"

    name = asset.get("name") or _host(asset.get("url"))
    return [
        name,
        (_host(asset.get("url")) or asset.get("url"), asset.get("url")),
        len(listed),
        stock["In stock"],
        stock["Out of stock"],
        stock["Unknown"],
        len(on_sale),
        (len(on_sale) / len(listed) * 100) if listed else None,
        round(statistics.mean(discounts), 1) if discounts else None,
        round(max(discounts), 1) if discounts else None,
        min(prices) if prices else None,
        statistics.median(prices) if prices else None,
        max(prices) if prices else None,
        currency_label,
        len(products) - len(listed),
        _parse_dt(asset.get("last_run_at")),
    ]


def _product_row(store: str, product: dict[str, Any]) -> list[Any]:
    offers = _offers(product)
    offer_prices = [o["price"] for o in offers]
    images = [u for u in product.get("image_urls") or [] if isinstance(u, str) and u]
    on_sale = bool(product.get("has_discount"))
    source = product.get("source_model")
    return [
        images[0] if images else None,
        store,
        (product.get("product_name") or product.get("product_url"), product.get("product_url")),
        "Delisted" if product.get("status") == "DELISTED" else "Listed",
        _stock_label(product.get("stock_status")),
        product.get("price"),
        product.get("currency"),
        _yes_no(on_sale),
        product.get("original_price") if on_sale else None,
        product.get("discounted_price") if on_sale else None,
        round(product["discount_percent"], 1) if on_sale and product.get("discount_percent") else None,
        min(offer_prices) if offer_prices else None,
        max(offer_prices) if offer_prices else None,
        len(offers),
        sum(1 for o in offers if o.get("availability_raw") == "in stock"),
        sum(1 for o in offers if _offer_discount(o) is not None),
        product.get("product_url"),
        images[0] if images else None,
        _text(" | ".join(images[1:])),
        _text(product.get("description")),
        SOURCE_LABELS.get(source, "AI extraction (verified on page)" if source else None),
        _parse_dt(product.get("created_at")),
        _parse_dt(product.get("last_checked_at")),
        _parse_dt(product.get("delisted_at")),
    ]


def _variant_rows(store: str, product: dict[str, Any]) -> list[list[Any]]:
    name = product.get("product_name") or product.get("product_url")
    link = (name, product.get("product_url"))
    offers = _offers(product)
    if not offers:
        return []
    # Default option first, then the order the page listed them in.
    offers = sorted(offers, key=lambda o: not o.get("is_default"))
    rows = []
    for offer in offers:
        discount = _offer_discount(offer)
        rows.append([
            store,
            link,
            offer.get("raw_label") or "Default",
            _yes_no(bool(offer.get("is_default"))),
            _stock_label(offer.get("availability_raw")),
            offer.get("price"),
            offer.get("currency") or product.get("currency"),
            _yes_no(discount is not None),
            offer.get("compare_at_price") if discount is not None else None,
            discount,
            product.get("product_url"),
        ])
    return rows


def build_workbook(assets: list[dict[str, Any]], products: list[dict[str, Any]]) -> list[Sheet]:
    """Assets in, sheets out. `products` are product_row() dicts (with
    `offers` and `image_urls` decoded); each is matched to its store by
    asset_id, so an "All Stores" export is the same call with every asset."""
    names = {a["id"]: a.get("name") or _host(a.get("url")) for a in assets}
    by_asset: dict[int, list[dict[str, Any]]] = {a["id"]: [] for a in assets}
    for product in products:
        by_asset.setdefault(product.get("asset_id"), []).append(product)

    def sort_key(p: dict[str, Any]) -> tuple:
        return (names.get(p.get("asset_id")) or "", p.get("status") == "DELISTED", (p.get("product_name") or "").lower())

    ordered = sorted((p for p in products if p.get("asset_id") in names), key=sort_key)

    summary = Sheet("Summary", SUMMARY_COLUMNS, [_summary_row(a, by_asset[a["id"]]) for a in assets])
    product_sheet = Sheet("Products", PRODUCT_COLUMNS, [_product_row(names[p["asset_id"]], p) for p in ordered])
    variant_sheet = Sheet("Variants", VARIANT_COLUMNS)
    for p in ordered:
        variant_sheet.rows.extend(_variant_rows(names[p["asset_id"]], p))
    return [summary, product_sheet, variant_sheet]


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def _is_web_url(value: Any) -> bool:
    return isinstance(value, str) and value.lower().startswith(("http://", "https://"))


def _sheet_formula_string(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def render_xlsx(sheets: list[Sheet], *, for_google: bool = False) -> bytes:
    """`for_google` keeps the Image column as =IMAGE() thumbnails (with rows
    tall enough to show them) for the Drive-converted Google Sheet. The plain
    .xlsx drops it: IMAGE() only exists in recent Excel 365 builds and shows
    #NAME? everywhere else, and the image URL columns carry the same data."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="1F2937")
    link_font = Font(color="1A56DB", underline="single")
    formats = {"money": "#,##0.00", "percent": "0%", "int": "0", "datetime": "yyyy-mm-dd hh:mm"}

    wb = Workbook()
    wb.remove(wb.active)
    for sheet in sheets:
        keep = [i for i, c in enumerate(sheet.columns) if c.kind != "image" or for_google]
        columns = [sheet.columns[i] for i in keep]
        ws = wb.create_sheet(sheet.title)

        for col_idx, column in enumerate(columns, start=1):
            cell = ws.cell(row=1, column=col_idx, value=column.header)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(vertical="center")
            ws.column_dimensions[get_column_letter(col_idx)].width = column.width

        has_images = False
        for row_idx, row in enumerate(sheet.rows, start=2):
            for col_idx, (column, value) in enumerate(zip(columns, (row[i] for i in keep)), start=1):
                cell = ws.cell(row=row_idx, column=col_idx)
                if column.kind == "image":
                    if _is_web_url(value):
                        cell.value = f"=IMAGE({_sheet_formula_string(value)})"
                        has_images = True
                    continue
                if column.kind == "link" and isinstance(value, tuple):
                    label, url = value
                    value = label
                    if _is_web_url(url):
                        cell.hyperlink = url
                        cell.font = link_font
                elif column.kind == "url" and _is_web_url(value):
                    cell.hyperlink = value
                    cell.font = link_font
                elif column.kind == "percent" and value is not None:
                    value = value / 100
                elif column.kind == "datetime" and isinstance(value, datetime):
                    # openpyxl refuses tz-aware datetimes; headers say UTC.
                    value = value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value
                cell.value = value
                if isinstance(value, str) and value.startswith("="):
                    # Scraped text is data, never a formula (a competitor's
                    # product named "=HYPERLINK(...)" must stay inert).
                    cell.data_type = "s"
                if column.kind in formats and value is not None:
                    cell.number_format = formats[column.kind]

        if has_images:
            for row_idx in range(2, len(sheet.rows) + 2):
                ws.row_dimensions[row_idx].height = 45  # points, ~60px

        ws.freeze_panes = "A2"
        if columns:
            ws.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{max(len(sheet.rows) + 1, 1)}"

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Google Sheets (via Drive conversion)
# ---------------------------------------------------------------------------

class GoogleExportError(RuntimeError):
    """A user-facing reason the Google Sheet couldn't be created."""


def _drive_service() -> Any:
    from googleapiclient.discovery import build
    from backend.app.modules.email.service import _build_google_credentials
    from backend.app.modules.email.repository import list_email_accounts

    accounts = [a for a in list_email_accounts() if a.get("active")]
    if not accounts:
        raise GoogleExportError("No Google account connected. Connect one under Triage first.")
    account = accounts[0]
    scopes = (account.get("metadata_json") or {}).get("scopes") or []
    if scopes and "https://www.googleapis.com/auth/drive" not in scopes:
        raise GoogleExportError(
            f"{account.get('email_address') or 'The connected account'} hasn't granted Drive access. "
            "Reconnect it under Triage."
        )
    try:
        creds = _build_google_credentials(account["id"])
    except Exception as exc:
        raise GoogleExportError("The connected Google account's sign-in has expired. Reconnect it under Triage.") from exc
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _export_folder_id(drive: Any) -> str | None:
    """Finds (or creates) the exports folder. Best effort: a Sheet in the
    Drive root is still a successful export, so failures only log."""
    try:
        query = (
            f"name = '{DRIVE_EXPORT_FOLDER}' and mimeType = '{DRIVE_FOLDER_MIME}' "
            "and trashed = false and 'root' in parents"
        )
        found = drive.files().list(q=query, fields="files(id)", pageSize=1, spaces="drive").execute().get("files", [])
        if found:
            return found[0]["id"]
        folder = drive.files().create(
            body={"name": DRIVE_EXPORT_FOLDER, "mimeType": DRIVE_FOLDER_MIME}, fields="id"
        ).execute()
        return folder["id"]
    except Exception as exc:
        logger.warning("Could not prepare Drive export folder, saving to Drive root: %s", exc)
        return None


def create_google_sheet(title: str, sheets: list[Sheet]) -> dict[str, str]:
    """Uploads the workbook to the connected account's Drive, converted to a
    native Google Sheet. Returns {"id", "url", "title"}."""
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaIoBaseUpload

    drive = _drive_service()
    content = render_xlsx(sheets, for_google=True)
    body: dict[str, Any] = {"name": title, "mimeType": GOOGLE_SHEET_MIME}
    folder_id = _export_folder_id(drive)
    if folder_id:
        body["parents"] = [folder_id]
    try:
        created = drive.files().create(
            body=body,
            media_body=MediaIoBaseUpload(io.BytesIO(content), mimetype=XLSX_MIME, resumable=False),
            fields="id, webViewLink, name",
        ).execute()
    except HttpError as exc:
        logger.error("Google Sheet export failed: %s", exc)
        raise GoogleExportError(f"Google Drive rejected the upload ({exc.status_code}).") from exc
    return {
        "id": created["id"],
        "url": created.get("webViewLink") or f"https://docs.google.com/spreadsheets/d/{created['id']}/edit",
        "title": created.get("name") or title,
    }
