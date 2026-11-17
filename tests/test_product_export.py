"""Module 1 export (backend/product_export.py): the workbook's column rules
and the .xlsx rendering. Pure — no DB, no Google calls."""
import io
from datetime import datetime

import openpyxl

from backend.app.modules.intelligence.export import build_workbook, export_title, render_xlsx

ASSET = {"id": 1, "name": "Allbirds", "url": "https://www.allbirds.com", "last_run_at": "2026-09-25T10:00:00+00:00"}


def _product(**extra):
    base = {
        "id": 1, "asset_id": 1, "product_name": "Tree Runner", "product_url": "https://www.allbirds.com/p/tree",
        "price": 98.0, "currency": "USD", "has_discount": False, "discount_percent": None,
        "original_price": None, "discounted_price": None, "stock_status": "in stock",
        "image_urls": ["https://cdn.example/a.jpg", "https://cdn.example/b.jpg"], "status": "SUCCESS",
        "offers": [{"raw_label": None, "price": 98.0, "compare_at_price": None, "currency": "USD",
                    "availability_raw": "in stock", "is_default": True}],
    }
    base.update(extra)
    return base


def _rows(sheet):
    headers = [c.header for c in sheet.columns]
    return [dict(zip(headers, row)) for row in sheet.rows]


def _load(sheets, **kwargs):
    return openpyxl.load_workbook(io.BytesIO(render_xlsx(sheets, **kwargs)))


def test_title_names_store_then_date():
    when = datetime(2026, 9, 26, 14, 30)
    assert export_title([ASSET], when, all_stores=False) == "Allbirds - Competitor Products - 2026-09-26"
    assert export_title([ASSET], when, all_stores=True) == "All Stores - Competitor Products - 2026-09-26"
    unsafe = {**ASSET, "name": 'A/B: "Shop"?'}
    assert export_title([unsafe], when, all_stores=False) == "A B Shop - Competitor Products - 2026-09-26"
    unnamed = {**ASSET, "name": None}
    assert export_title([unnamed], when, all_stores=False).startswith("allbirds.com - ")


def test_every_product_row_carries_its_store_name():
    other = {"id": 2, "name": "Rothys", "url": "https://rothys.com"}
    sheets = build_workbook([ASSET, other], [_product(), _product(id=2, asset_id=2, product_name="Flat")])
    stores = {r["Product"][0]: r["Store"] for r in _rows(sheets[1])}
    assert stores == {"Tree Runner": "Allbirds", "Flat": "Rothys"}


def test_sale_writes_original_sale_price_and_percent_together():
    on_sale = _product(has_discount=True, discount_percent=30.0, original_price=120.0, discounted_price=84.0,
                       offers=[{"raw_label": "Size 9", "price": 98.0, "compare_at_price": None, "is_default": True,
                                "availability_raw": "in stock"},
                               {"raw_label": "Size 10", "price": 84.0, "compare_at_price": 120.0,
                                "availability_raw": "out of stock"}])
    row = _rows(build_workbook([ASSET], [on_sale])[1])[0]
    assert (row["On Sale"], row["Original Price"], row["Sale Price"], row["Discount"]) == ("Yes", 120.0, 84.0, 30.0)
    assert (row["Variants"], row["Variants In Stock"], row["Variants On Sale"]) == (2, 1, 1)
    assert (row["Lowest Variant Price"], row["Highest Variant Price"]) == (84.0, 98.0)

    not_on_sale = _rows(build_workbook([ASSET], [_product()])[1])[0]
    assert (not_on_sale["On Sale"], not_on_sale["Original Price"], not_on_sale["Discount"]) == ("No", None, None)


def test_variants_sheet_has_one_row_per_offer_default_first():
    product = _product(offers=[
        {"raw_label": "Large", "price": 110.0, "compare_at_price": None, "availability_raw": "out of stock"},
        {"raw_label": "Small", "price": 98.0, "compare_at_price": 140.0, "availability_raw": "in stock", "is_default": True},
    ])
    rows = _rows(build_workbook([ASSET], [product])[2])
    assert [r["Variant / Option"] for r in rows] == ["Small", "Large"]
    assert (rows[0]["On Sale"], rows[0]["Discount"], rows[1]["Stock"]) == ("Yes", 30.0, "Out of stock")


def test_summary_counts_listed_products_only():
    products = [
        _product(),
        _product(id=2, stock_status="out of stock", has_discount=True, discount_percent=20.0),
        _product(id=3, status="DELISTED"),
    ]
    row = _rows(build_workbook([ASSET], products)[0])[0]
    assert (row["Listed Products"], row["In Stock"], row["Out of Stock"], row["Delisted"]) == (2, 1, 1, 1)
    assert (row["On Sale"], row["Share On Sale"], row["Deepest Discount"]) == (1, 50.0, 20.0)


def test_xlsx_layout_links_and_percentages():
    on_sale = _product(has_discount=True, discount_percent=25.0, original_price=100.0, discounted_price=75.0)
    wb = _load(build_workbook([ASSET], [on_sale]))
    assert wb.sheetnames == ["Summary", "Products", "Variants"]
    ws = wb["Products"]
    headers = [c.value for c in ws[1]]
    assert "Image" not in headers  # =IMAGE() is Google-only
    assert ws.freeze_panes == "A2" and ws.auto_filter.ref
    product_cell = ws.cell(2, headers.index("Product") + 1)
    assert product_cell.value == "Tree Runner"
    assert product_cell.hyperlink.target == "https://www.allbirds.com/p/tree"
    discount = ws.cell(2, headers.index("Discount") + 1)
    assert discount.value == 0.25 and discount.number_format == "0%"


def test_google_render_adds_image_thumbnails():
    ws = _load(build_workbook([ASSET], [_product()]), for_google=True)["Products"]
    assert ws.cell(1, 1).value == "Image"
    assert ws.cell(2, 1).value == '=IMAGE("https://cdn.example/a.jpg")'


def test_scraped_text_is_never_written_as_a_formula():
    hostile = _product(product_name='=HYPERLINK("http://evil.example","click")', description="=1+1")
    ws = _load(build_workbook([ASSET], [hostile]), for_google=True)["Products"]
    for cell in ws[2]:
        if isinstance(cell.value, str) and cell.value.startswith("=") and cell.column != 1:
            assert cell.data_type == "s", cell.coordinate


def test_non_web_urls_are_not_hyperlinked():
    ws = _load(build_workbook([ASSET], [_product(product_url="javascript:alert(1)")]))["Products"]
    headers = [c.value for c in ws[1]]
    assert ws.cell(2, headers.index("Product") + 1).hyperlink is None
