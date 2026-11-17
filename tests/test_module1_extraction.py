"""Module 1 extraction accuracy: structured-data parsing, price parsing,
discovery filtering and the LLM-result gates in backend/extractor.py.
Pure functions over saved/synthetic page content — no network, no DB."""
import json
from pathlib import Path

import pytest

from backend.app.modules.intelligence import extractor as ex

FIXTURES = Path(__file__).parent / "fixtures" / "module1"


def _jsonld_page(*blocks) -> str:
    scripts = "".join(f'<script type="application/ld+json">{json.dumps(b)}</script>' for b in blocks)
    return f"<html><head>{scripts}</head><body></body></html>"


def _bundle(text="", html="", markdown=""):
    return ex.PageBundle(url="https://s.test/p", final_url="https://s.test/p", title="T",
                         html=html, markdown=markdown, text=text, image_urls=[])


# ---- JSON-LD --------------------------------------------------------------

def test_woocommerce_graph_product_real_fixture():
    """Real WooCommerce markup (@graph wrapper): previously returned None,
    sending every WooCommerce product through render + LLM."""
    html = (FIXTURES / "woocommerce_graph_product.html").read_text(encoding="utf-8")
    result = ex.extract_product_jsonld(html, "https://scrapeme.live/shop/Bulbasaur/")
    assert result is not None
    assert result["product_name"] == "Bulbasaur"
    assert result["price"] == 63.0
    assert result["currency"] == "GBP"
    assert result["stock_status"] == "in stock"
    assert result["image_urls"] == ["https://scrapeme.live/wp-content/uploads/2018/08/001.png"]
    assert ex._jsonld_is_sufficient(result)

    # extract_product() passes JSON-LD results through _validate_payload,
    # which re-normalizes offers; stock/currency must survive that trip.
    validated = ex._validate_payload(result, _bundle(html=html))
    assert (validated["stock_status"], validated["currency"], validated["price"]) == ("in stock", "GBP", 63.0)


def test_product_group_variants_each_become_offers():
    html = _jsonld_page({
        "@context": "https://schema.org",
        "@type": "ProductGroup",
        "name": "Runner",
        "hasVariant": [
            {"@type": "Product", "name": "Runner - Size 8",
             "offers": {"@type": "Offer", "price": "120.00", "priceCurrency": "USD", "availability": "https://schema.org/InStock"}},
            {"@type": "Product", "name": "Runner - Size 9",
             "offers": {"@type": "Offer", "price": "120.00", "priceCurrency": "USD", "availability": "https://schema.org/OutOfStock"}},
        ],
    })
    result = ex.extract_product_jsonld(html, "https://s.test/runner")
    assert [o["raw_label"] for o in result["offers"]] == ["Runner - Size 8", "Runner - Size 9"]
    assert [o["availability_raw"] for o in result["offers"]] == ["in stock", "out of stock"]
    assert result["price"] == 120.0 and result["currency"] == "USD"
    assert result["stock_status"] == "in stock"  # at least one variant buyable


def test_strikethrough_price_specification_is_a_discount():
    html = _jsonld_page({
        "@type": "Product", "name": "Kettle",
        "offers": {"@type": "Offer", "priceCurrency": "EUR", "availability": "InStock", "priceSpecification": [
            {"@type": "UnitPriceSpecification", "price": 39.99},
            {"@type": "UnitPriceSpecification", "priceType": "https://schema.org/StrikethroughPrice", "price": 49.99},
        ]},
    })
    result = ex.extract_product_jsonld(html, "https://s.test/kettle")
    assert result["price"] == 39.99
    assert result["has_discount"] is True
    assert result["original_price"] == 49.99 and result["discounted_price"] == 39.99
    assert result["discount_percent"] == pytest.approx(20.0, abs=0.05)
    assert result["currency"] == "EUR"


def test_aggregate_offer_and_main_entity():
    html = _jsonld_page({
        "@type": "ItemPage",
        "mainEntity": {"@type": "Product", "name": "Tee",
                       "offers": {"@type": "AggregateOffer", "lowPrice": "15", "highPrice": "25", "offerCount": 3, "priceCurrency": "GBP"}},
    })
    result = ex.extract_product_jsonld(html, "https://s.test/tee")
    assert [(o["raw_label"], o["price"]) for o in result["offers"]] == [("Lowest of 3 options", 15.0), ("Highest of 3 options", 25.0)]


def test_non_product_jsonld_is_ignored():
    html = _jsonld_page({"@context": "https://schema.org", "@graph": [{"@type": "WebPage", "name": "About us"}]})
    assert ex.extract_product_jsonld(html, "https://s.test/about") is None


# ---- prices / currency / headline ----------------------------------------

@pytest.mark.parametrize("raw, expected", [
    ("129.00", 129.0), ("$1,281.99", 1281.99), ("£51.77", 51.77), ("1.299,00 €", 1299.0),
    ("EUR 12,50", 12.5), ("1,299", 1299.0), (42, 42.0), ("", None), ("Sold out", None), (None, None),
])
def test_safe_float(raw, expected):
    assert ex._safe_float(raw) == expected


def test_currency_normalization():
    assert ex._normalize_currency("gbp") == "GBP"
    assert ex._normalize_currency("£") == "GBP"
    assert ex._normalize_currency("$") is None  # USD/CAD/AUD/... — not guessed
    assert ex._normalize_currency("dollars") is None


def test_headline_reports_deepest_discount_across_offers():
    offers = [
        ex._normalize_offer("S", "100", None, currency="USD", availability=True, is_default=True),
        ex._normalize_offer("M", "70", "100", currency="USD", availability=True),
    ]
    headline = ex._derive_headline_from_offers(offers)
    assert headline["price"] == 100.0  # default offer stays the headline price
    assert headline["has_discount"] is True and headline["discount_percent"] == 30.0
    assert (headline["original_price"], headline["discounted_price"]) == (100.0, 70.0)


def test_zero_or_negative_price_is_not_an_offer():
    assert ex._normalize_offer(None, "0.00") is None


# ---- gates -----------------------------------------------------------------

def test_result_has_price():
    assert not ex.result_has_price({"offers": []})
    assert not ex.result_has_price(None)
    assert ex.result_has_price({"offers": [{"price": 5.0}]})


@pytest.mark.parametrize("text, expected", [
    ("Bulbasaur £63.00 Add to basket", True),
    ("Now only 1.299,00 € inkl. MwSt.", True),
    ("Price: USD 12", True),
    ("Rs. 4,500", True),
    ("Our privacy policy explains how we use cookies", False),
    ("body{margin:0} .x{padding:12px}", False),
])
def test_price_signal(text, expected):
    assert ex._has_price_signal(_bundle(text=text)) is expected


def test_llm_offers_must_appear_on_page():
    bundle = _bundle(text="Dell XPS 13 — $1,281.99 (was $1,499.00)")
    offers = [
        {"raw_label": None, "price": 1281.99, "compare_at_price": 1499.0, "is_default": True},
        {"raw_label": "hallucinated", "price": 999.0, "compare_at_price": None, "is_default": False},
    ]
    verified = ex._verify_llm_offers(offers, bundle)
    assert [o["price"] for o in verified] == [1281.99]
    assert verified[0]["compare_at_price"] == 1499.0

    # A made-up "was" price is dropped, the real price kept.
    offers = [{"raw_label": None, "price": 1281.99, "compare_at_price": 1800.0, "is_default": True}]
    assert ex._verify_llm_offers(offers, bundle)[0]["compare_at_price"] is None


def test_price_match_does_not_hit_other_numbers():
    assert not ex._price_appears_on_page(63.0, "Only 163 left, SKU 6300")
    assert ex._price_appears_on_page(63.0, "Price £63")


# ---- discovery -------------------------------------------------------------

@pytest.mark.parametrize("url", [
    "https://b.test/static/oscar/css/styles.css",
    "https://b.test/static/oscar/favicon.ico",
    "https://b.test/static/oscar/js/bootstrap-datetimepicker/bootstrap-datetimepicker.js",
    "https://b.test/wp-content/uploads/2018/08/001.png",
])
def test_assets_are_never_products(url):
    assert ex._is_asset_url(url)
    assert not ex._looks_like_product_url(url, "https://b.test")


def test_product_sitemap_detection():
    assert ex._is_product_sitemap("https://s.test/wp-sitemap-posts-product-1.xml")
    assert ex._is_product_sitemap("https://s.test/product-sitemap.xml")
    assert ex._is_product_sitemap("https://s.test/xmlsitemap.php?type=products&page=1")
    assert not ex._is_product_sitemap("https://s.test/wp-sitemap-taxonomies-product_cat-1.xml")
    assert not ex._is_product_sitemap("https://s.test/wp-sitemap-posts-property-1.xml")


def test_shopify_checkout_addons_are_not_products():
    assert ex._is_shopify_non_product({"handle": "free-returns-coverage", "product_type": "return,package_protection", "tags": []})
    assert ex._is_shopify_non_product({"handle": "gift-card", "product_type": "", "tags": []})
    assert not ex._is_shopify_non_product({"handle": "mens-tree-dashers", "product_type": "Shoes", "tags": ["mens"]})
