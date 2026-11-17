from __future__ import annotations

import asyncio
import json
import os
import re
import textwrap
import time
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from crawl4ai import AsyncWebCrawler, BrowserConfig, CacheMode, CrawlerRunConfig
from groq import Groq

from backend.app.modules.intelligence.repository import count_usage, log_usage
from backend.app.core.settings import settings
from backend.app.core.llm_rate_limit import acquire_groq_slot

USER_AGENT = "ArcAgent/1.0 (+https://localhost)"
DEFAULT_MODEL = os.getenv("GROQ_TEXT_MODEL", "openai/gpt-oss-120b")
MAX_GROQ_PER_DAY = settings.groq_max_calls_per_day

# Real headless-browser renders are the one thing on a small (2 OCPU / 12GB)
# box that can exhaust RAM outright, so they're capped separately and far
# lower than everything else. Cheap I/O-bound work (static HTTP fetches,
# Groq calls) doesn't carry that risk, so it gets a much higher ceiling —
# this is what actually lets a store with hundreds of products finish in a
# reasonable time: most of them resolve through the cheap tiers (Shopify
# catalog / JSON-LD) and were previously throttled down to the render
# concurrency for no reason.
MAX_CONCURRENT_RENDERS = int(os.getenv("MAX_CONCURRENT_RENDERS", "2"))
MAX_CONCURRENT_EXTRACTIONS = int(os.getenv("MAX_CONCURRENT_EXTRACTIONS", "8"))

class _RenderLease:
    """One acquired render slot. Holds the local semaphore permit for its
    whole lifetime and, when Redis is available, also holds a lease token
    in the distributed sorted-set semaphore — released on __aexit__ either
    way."""

    def __init__(self, gate: "RenderGate") -> None:
        self._gate = gate
        self._token: str | None = None

    async def __aenter__(self) -> "_RenderLease":
        await self._gate._local.acquire()
        try:
            redis = await self._gate._get_redis()
            if redis is not None:
                # A colliding token would make ZADD update an existing
                # member's score instead of adding a new one, silently
                # under-counting real concurrent holders — pid+timestamp
                # isn't unique enough (multiple coroutines in the same
                # process can land in the same timer tick, especially on
                # Windows' coarser clock resolution), so use a real UUID.
                token = f"{os.getpid()}:{uuid.uuid4().hex}"
                while True:
                    now = time.time()
                    try:
                        # Sweep expired leases, count what's left, and admit
                        # this token only if there's room — as one atomic
                        # Lua script. Doing this as separate ZADD/ZRANK
                        # round-trips (the first version of this) is racy:
                        # several concurrent acquirers can each check the
                        # set's state before the others' ZADDs have landed
                        # and all observe a rank under the limit, letting
                        # more than `limit` through at once. A script runs
                        # atomically on the server, so there's no window
                        # between the count and the add for another
                        # acquirer to interleave into.
                        accepted = await self._gate._acquire_script(
                            keys=[self._gate.REDIS_KEY],
                            args=[now, self._gate.LEASE_SECONDS, self._gate._limit, token],
                        )
                    except Exception:
                        # Redis died mid-use — degrade to the local-only cap
                        # rather than block scraping on a dead broker.
                        self._gate._redis = None
                        break
                    if accepted:
                        self._token = token
                        break
                    await asyncio.sleep(0.5)
        except Exception:
            self._gate._local.release()
            raise
        return self

    async def __aexit__(self, *exc: Any) -> None:
        if self._gate._redis is not None and self._token is not None:
            try:
                await self._gate._redis.zrem(self._gate.REDIS_KEY, self._token)
            except Exception:
                pass
        self._gate._local.release()


class RenderGate:
    """Caps concurrent real-browser renders — the one resource on a small
    (2 OCPU / 12GB) box that can actually exhaust RAM outright.

    Bounds this process locally with a plain asyncio.Semaphore, which is
    all that's needed when only one process renders at a time. But the
    FastAPI API process (manual "Scrape now") and the Celery worker process
    (the weekly monitor) both import this module independently — a
    process-local cap alone lets each grant its own MAX_CONCURRENT_RENDERS
    at the same time, doubling the real ceiling. When Redis (already a
    hard dependency for Celery) is reachable, this also coordinates across
    processes via a lease-based distributed semaphore — a Redis sorted set
    scored by acquire time, with stale leases past LEASE_SECONDS swept out
    on every acquire attempt so a crashed process can't permanently hold a
    slot. If Redis is unreachable, it degrades to the local-only cap rather
    than block scraping on a dead broker."""

    REDIS_KEY = "arcagent:render_slots"
    LEASE_SECONDS = 120

    # KEYS[1]=set key, ARGV=[now, lease_seconds, limit, token]. Sweeping
    # expired leases, counting survivors, and conditionally adding the new
    # token all happen in one server-side atomic step — see the comment in
    # _RenderLease.__aenter__ for why that matters.
    _ACQUIRE_LUA = """
        local key = KEYS[1]
        local now = tonumber(ARGV[1])
        local lease = tonumber(ARGV[2])
        local limit = tonumber(ARGV[3])
        local token = ARGV[4]
        redis.call('ZREMRANGEBYSCORE', key, 0, now - lease)
        if redis.call('ZCARD', key) < limit then
            redis.call('ZADD', key, now, token)
            return 1
        end
        return 0
    """

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._local = asyncio.Semaphore(limit)
        self._redis: Any = None
        self._redis_checked = False
        self._redis_lock = asyncio.Lock()
        self._acquire_script: Any = None

    async def _get_redis(self):
        # Several of this gate's own callers can race in here at once (e.g.
        # gate_a's 3 concurrent leases all calling this on first use).
        # Deliberately no unprotected "if checked: return" fast path before
        # the lock — that was tried and is exactly the bug this replaced:
        # the flag was readable (and read as True) before the connection it
        # describes was actually assigned, so a second caller could race
        # past the check while the first was still mid-await on
        # ping()/register_script() and get back a `None` that was never
        # the real answer. An uncontended asyncio.Lock().acquire() is cheap
        # enough that there's no real cost to always taking it here.
        async with self._redis_lock:
            if self._redis_checked:
                return self._redis
            self._redis_checked = True
            try:
                import redis.asyncio as aioredis
                client = aioredis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
                await client.ping()
                self._redis = client
                self._acquire_script = client.register_script(self._ACQUIRE_LUA)
            except Exception:
                self._redis = None
            return self._redis

    def acquire(self) -> _RenderLease:
        return _RenderLease(self)


RENDER_GATE = RenderGate(MAX_CONCURRENT_RENDERS)

# How long a store's fetched catalog/offer data stays usable within a single
# discover-then-extract run without being re-fetched.
_CATALOG_CACHE_TTL_SECONDS = 900
_SHOPIFY_CACHE: dict[str, tuple[float, dict[str, dict[str, Any]]]] = {}

EXCLUDE_PATH_PARTS = (
    "collection",
    "category",
    "categories",
    "blog",
    "blogs",
    "article",
    "articles",
    "news",
    "/pages/",
    "policy",
    "policies",
    "terms",
    "privacy",
    "shipping",
    "returns",
    "contact",
    "about",
    "account",
    "login",
    "register",
    "cart",
    "checkout",
    "search",
    # (Static assets / CMS plumbing paths are rejected by _is_asset_url.)
    "/feed",
    "/tag/",
    "/author/",
    "wishlist",
)

# Without these (and _is_asset_url's paths), a homepage crawl of a site with
# no sitemap "discovered" /static/.../styles.css as a product.
EXCLUDE_EXTENSIONS = (
    ".md",
    ".txt",
    ".xml",
    ".json",
    ".csv",
    ".pdf",
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".avif",
    ".gif",
    ".svg",
    ".ico",
    ".css",
    ".js",
    ".map",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".mp4",
    ".webm",
    ".mp3",
    ".zip",
    ".gz",
    ".rss",
    ".atom",
)

# Shopify catalog entries that are checkout add-ons, not products a
# competitor sells (e.g. Allbirds' "Free Returns Coverage", product_type
# "return,package_protection"). Matched against handle, product_type and tags.
SHOPIFY_NON_PRODUCT_MARKERS = (
    "package_protection",
    "package-protection",
    "shipping_protection",
    "shipping-protection",
    "returns-coverage",
    "return-coverage",
    "gift-card",
    "giftcard",
    "gift card",
)


@dataclass
class PageBundle:
    url: str
    final_url: str
    title: str
    html: str
    markdown: str
    text: str
    image_urls: list[str]


def _utcnow() -> str:
    return datetime.utcnow().isoformat(timespec="seconds")


def _normalized_model_name(model_key: str | None) -> str:
    if not model_key:
        return DEFAULT_MODEL
    mapping = {
        "llama": "openai/gpt-oss-120b",
        "llama-3.3-70b-versatile": "openai/gpt-oss-120b",
        "llama3-70b-8192": "openai/gpt-oss-120b",
        "gpt-oss": "openai/gpt-oss-120b",
        "openai/gpt-oss-120b": "openai/gpt-oss-120b",
    }
    return mapping.get(model_key.lower(), model_key)


def _clean_text(text: str) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text


def _safe_float(value: Any) -> float | None:
    """Parses a price from whatever a source hands over: a number, "129.00",
    "$1,299.99", "£51.77", "1.299,00 €", "EUR 12,50". Stripping only "$" and
    "," (the previous behaviour) returned None for any other currency symbol
    and turned European "1.299,00" into 1.299 — off by 1000x."""
    if value in (None, "", "null") or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = re.sub(r"[^\d.,\-]", "", str(value))
    if not re.search(r"\d", text):
        return None
    if "," in text and "." in text:
        # Whichever separator comes last is the decimal point.
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        # "1,299" / "12,500,000" are thousands groups; "12,50" is a decimal.
        text = text.replace(",", "") if re.fullmatch(r"-?\d{1,3}(,\d{3})+", text) else text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


_CURRENCY_SYMBOLS = {"£": "GBP", "€": "EUR", "₹": "INR", "₩": "KRW", "₽": "RUB", "₺": "TRY", "₪": "ILS", "฿": "THB", "₫": "VND", "₱": "PHP"}


def _normalize_currency(value: Any) -> str | None:
    """ISO 4217 code or None. Unambiguous symbols are mapped; "$" and "¥" are
    shared by several currencies, so they're left unknown rather than guessed."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if text in _CURRENCY_SYMBOLS:
        return _CURRENCY_SYMBOLS[text]
    text = text.upper()
    return text if re.fullmatch(r"[A-Z]{3}", text) else None


def _derive_headline_from_offers(offers: list[dict[str, Any]]) -> dict[str, Any]:
    """Every extraction tier (Shopify catalog, JSON-LD, LLM) produces the same
    `offers` list — every distinct price/purchase option found on the page,
    verbatim, with no attempt to classify what a site calls it (site wording
    for "subscription" vs "one-time" isn't standardized, so guessing is
    exactly what produced the wrong-price bugs this replaces). This derives
    the single headline price/discount Product's existing columns (and every
    downstream alert/UI/CSV) expect, from that list, without discarding it."""
    valid = [o for o in offers if isinstance(o, dict) and o.get("price") is not None]
    if not valid:
        return {
            "price": None,
            "currency": None,
            "original_price": None,
            "discounted_price": None,
            "discount_percent": None,
            "has_discount": False,
            "stock_status": "unknown",
        }

    default = next((o for o in valid if o.get("is_default")), valid[0])
    price = default.get("price")
    currency = default.get("currency") or next((o.get("currency") for o in valid if o.get("currency")), None)

    # The discount fields report the deepest markdown across ALL offers, not
    # just the default one: a sale on any size/pack/plan is a sale a
    # competitor monitor needs to see, and reading only offers[0] missed
    # every sale that didn't happen to include the first variant.
    # original_price/discounted_price are that discounted offer's pair.
    best = None
    for offer in valid:
        compare_at = offer.get("compare_at_price")
        if compare_at is not None and compare_at > offer["price"]:
            pct = (compare_at - offer["price"]) / compare_at * 100
            if best is None or pct > best[0]:
                best = (pct, offer)
    has_discount = best is not None
    discount_percent = round(best[0], 2) if best else None

    stocks = {(o.get("availability_raw") or "unknown") for o in offers if isinstance(o, dict)}
    if "in stock" in stocks:
        stock_status = "in stock"
    elif stocks == {"out of stock"}:
        stock_status = "out of stock"
    else:
        stock_status = "unknown"

    return {
        "price": price,
        "currency": currency,
        "original_price": best[1]["compare_at_price"] if best else None,
        "discounted_price": best[1]["price"] if best else None,
        "discount_percent": discount_percent,
        "has_discount": has_discount,
        "stock_status": stock_status,
    }


def _normalize_offer(raw_label: Any, price: Any, compare_at_price: Any = None, currency: Any = None,
                      availability: Any = None, is_default: bool = False) -> dict[str, Any] | None:
    price_f = _safe_float(price)
    if price_f is None or price_f <= 0:
        return None
    compare_f = _safe_float(compare_at_price)
    if compare_f is not None and compare_f <= price_f:
        compare_f = None
    availability_raw = "unknown"
    if isinstance(availability, str):
        low = availability.lower()
        if "instock" in low.replace(" ", "") or low in {"in stock", "true", "available"}:
            availability_raw = "in stock"
        elif "outofstock" in low.replace(" ", "") or low in {"out of stock", "false", "unavailable", "sold out"}:
            availability_raw = "out of stock"
    elif isinstance(availability, bool):
        availability_raw = "in stock" if availability else "out of stock"
    label = str(raw_label).strip() if raw_label not in (None, "", "Default Title") else None
    return {
        "raw_label": label,
        "price": price_f,
        "compare_at_price": compare_f,
        "currency": _normalize_currency(currency),
        "availability_raw": availability_raw,
        "is_default": bool(is_default),
    }


def _extract_title(html: str, fallback_url: str) -> str:
    match = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.I | re.S)
    if match:
        title = re.sub(r"<[^>]+>", "", match.group(1)).strip()
        if title:
            return title
    match = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    if match:
        title = re.sub(r"<[^>]+>", "", match.group(1)).strip()
        if title:
            return title
    slug = urlparse(fallback_url).path.rstrip("/").split("/")[-1]
    slug = slug.replace("-", " ").replace("_", " ").strip()
    return slug.title() if slug else fallback_url


def _extract_image_urls(html: str, base_url: str) -> list[str]:
    candidates: list[str] = []
    patterns = [
        r'<img[^>]+src=["\']([^"\']+)["\']',
        r'<img[^>]+data-src=["\']([^"\']+)["\']',
        r'<img[^>]+data-lazy-src=["\']([^"\']+)["\']',
        r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
    ]
    for pattern in patterns:
        for value in re.findall(pattern, html, re.I | re.S):
            absolute = urljoin(base_url, value.strip())
            if absolute not in candidates:
                candidates.append(absolute)
    for srcset in re.findall(r'<img[^>]+srcset=["\']([^"\']+)["\']', html, re.I | re.S):
        for part in srcset.split(","):
            candidate = part.strip().split(" ")[0]
            if candidate:
                absolute = urljoin(base_url, candidate)
                if absolute not in candidates:
                    candidates.append(absolute)
    return candidates[:12]


def _strip_noise(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript|template|svg|iframe)[^>]*>.*?</\1>", " ", html)
    html = re.sub(r"(?is)<header[^>]*>.*?</header>", " ", html)
    html = re.sub(r"(?is)<footer[^>]*>.*?</footer>", " ", html)
    html = re.sub(r"(?is)<nav[^>]*>.*?</nav>", " ", html)
    html = re.sub(r"(?is)<form[^>]*>.*?</form>", " ", html)
    html = re.sub(r"(?is)<aside[^>]*>.*?</aside>", " ", html)
    html = re.sub(r"(?is)<button[^>]*>.*?</button>", " ", html)
    html = re.sub(r"(?is)<div[^>]*(cart|drawer|popup|modal|cookie|newsletter)[^>]*>.*?</div>", " ", html)
    html = re.sub(r"(?is)<[^>]+>", " ", html)
    html = re.sub(r"\s+", " ", html)
    return html.strip()


async def _try_static_fetch(url: str) -> PageBundle | None:
    """Tier 1: a plain HTTP GET, no browser. Cheap enough to attempt on every
    URL before ever paying for a rendered page — succeeds for any site that
    doesn't need JS to show its product/pricing data (which is most sites
    with usable JSON-LD, since that's server-rendered)."""
    try:
        async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=20) as client:
            resp = await client.get(url)
    except Exception:
        return None
    if resp.status_code >= 400:
        return None
    html = resp.text or ""
    if len(html) < 200:
        return None
    final_url = str(resp.url)
    title = _extract_title(html, final_url)
    images = _extract_image_urls(html, final_url)
    text = _strip_noise(html)
    return PageBundle(
        url=url,
        final_url=final_url,
        title=title,
        html=html,
        markdown=_clean_text(text),
        text=_clean_text(text),
        image_urls=images,
    )


class SharedCrawler:
    """Wraps one AsyncWebCrawler (one real browser process) so a whole
    extraction run reuses it across every URL that actually needs rendering,
    instead of paying full browser-launch cost per URL. The browser itself is
    only started lazily, on the first URL that actually needs tier-3
    rendering — most stores resolve entirely through the cheaper tiers and
    never touch it."""

    def __init__(self) -> None:
        self._crawler: AsyncWebCrawler | None = None
        self._lock = asyncio.Lock()

    async def get(self) -> AsyncWebCrawler:
        if self._crawler is None:
            async with self._lock:
                if self._crawler is None:
                    crawler = AsyncWebCrawler(config=BrowserConfig(
                        headless=True,
                        enable_stealth=True,
                        java_script_enabled=True,
                        verbose=False,
                    ))
                    await crawler.start()
                    self._crawler = crawler
        return self._crawler

    async def close(self) -> None:
        if self._crawler is not None:
            await self._crawler.close()
            self._crawler = None


async def check_browser_health(timeout_seconds: float = 30.0) -> dict[str, Any]:
    """Launches a real browser and renders a trivial page, end to end — the
    one thing that can't be verified by importing crawl4ai/Playwright
    successfully, since the actual Chromium binary launch is
    architecture/platform-specific (this matters concretely on an ARM64
    Ampere A1 host, which isn't the platform this was developed/tested on).
    Meant to be hit once right after deploying to a new host, not on a
    request path — a slow/failing browser here is exactly the failure mode
    that would otherwise only surface as opaque per-product timeouts deep
    inside a scrape run."""
    started = time.time()
    try:
        async with asyncio.timeout(timeout_seconds):
            crawler = AsyncWebCrawler(config=BrowserConfig(headless=True, enable_stealth=True, verbose=False))
            await crawler.start()
            try:
                result = await crawler.arun(
                    "https://example.com",
                    config=CrawlerRunConfig(cache_mode=CacheMode.BYPASS, page_timeout=15000, verbose=False),
                )
            finally:
                await crawler.close()
        return {
            "ok": bool(result.success),
            "elapsed_seconds": round(time.time() - started, 2),
            "html_length": len(getattr(result, "html", "") or ""),
        }
    except Exception as exc:
        return {
            "ok": False,
            "elapsed_seconds": round(time.time() - started, 2),
            "error": f"{type(exc).__name__}: {exc}",
        }


def _is_shopify_catalog_payload(data: Any) -> bool:
    return isinstance(data, dict) and isinstance(data.get("products"), list)


async def _fetch_shopify_catalog(base: str) -> dict[str, dict[str, Any]]:
    """Shopify stores expose their full catalog — every product, every
    variant, every price and compare-at price and stock flag — at
    /products.json with no auth and no browser. When it's there, it's a
    strictly better source than anything we could scrape or guess: it
    replaces discovery AND per-page extraction with one cheap paginated
    fetch, and it can't confuse a subscription price for a one-time price
    because every variant is already broken out. Returns {product_url:
    extraction_result}, or {} if this isn't a Shopify store / the endpoint
    isn't exposed."""
    results: dict[str, dict[str, Any]] = {}
    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=30) as client:
        currency = await _fetch_shopify_currency(client, base)
        page = 1
        while page <= 40:  # 40 * 250 = 10,000 products; generous, bounded
            try:
                resp = await client.get(f"{base}/products.json", params={"limit": 250, "page": page})
            except Exception:
                break
            if resp.status_code >= 400:
                break
            try:
                data = resp.json()
            except Exception:
                break
            if not _is_shopify_catalog_payload(data):
                break
            products = data.get("products") or []
            if not products:
                break
            for item in products:
                if not isinstance(item, dict):
                    continue
                handle = item.get("handle")
                if not handle or _is_shopify_non_product(item):
                    continue
                product_url = f"{base}/products/{handle}"
                offers = []
                for idx, variant in enumerate(item.get("variants") or []):
                    offer = _normalize_offer(
                        variant.get("title"),
                        variant.get("price"),
                        variant.get("compare_at_price"),
                        currency=currency,
                        availability=variant.get("available"),
                        is_default=(idx == 0),
                    )
                    if offer:
                        offers.append(offer)
                images = [img.get("src") for img in (item.get("images") or []) if isinstance(img, dict) and img.get("src")]
                description = _clean_text(re.sub(r"<[^>]+>", " ", item.get("body_html") or ""))[:2000] or None
                headline = _derive_headline_from_offers(offers)
                results[product_url] = {
                    "product_name": item.get("title"),
                    "product_url": product_url,
                    "final_url": product_url,
                    "bundle_title": item.get("title"),
                    "description": description,
                    "image_urls": [urljoin(base + "/", img) for img in images[:12]],
                    "offers": offers,
                    "source_model": "shopify-json",
                    **headline,
                }
            if len(products) < 250:
                break
            page += 1
    return results


def _is_shopify_non_product(item: dict[str, Any]) -> bool:
    tags = item.get("tags") or []
    if isinstance(tags, str):
        tags = [tags]
    haystack = " ".join([str(item.get("handle") or ""), str(item.get("product_type") or ""), *map(str, tags)]).lower()
    return any(marker in haystack for marker in SHOPIFY_NON_PRODUCT_MARKERS)


async def _fetch_shopify_currency(client: httpx.AsyncClient, base: str) -> str | None:
    """products.json carries prices but no currency; the store's /meta.json
    (and /cart.js as a fallback) states it."""
    for path in ("/meta.json", "/cart.js"):
        try:
            resp = await client.get(f"{base}{path}")
            if resp.status_code < 400:
                currency = _normalize_currency(resp.json().get("currency"))
                if currency:
                    return currency
        except Exception:
            continue
    return None


async def _get_shopify_catalog_cached(base: str) -> dict[str, dict[str, Any]] | None:
    cached = _SHOPIFY_CACHE.get(base)
    if cached and (time.time() - cached[0]) < _CATALOG_CACHE_TTL_SECONDS:
        return cached[1]
    catalog = await _fetch_shopify_catalog(base)
    if catalog:
        _SHOPIFY_CACHE[base] = (time.time(), catalog)
        return catalog
    _SHOPIFY_CACHE.pop(base, None)
    return None


async def render_page(url: str, *, crawler: "SharedCrawler | AsyncWebCrawler | None" = None) -> PageBundle:
    run_cfg = CrawlerRunConfig(
        cache_mode=CacheMode.BYPASS,
        wait_until="domcontentloaded",
        page_timeout=60000,
        delay_before_return_html=2.0,
        remove_overlay_elements=True,
        excluded_tags=["style", "noscript", "template"],
        verbose=False,
    )
    async with RENDER_GATE.acquire():
        if isinstance(crawler, SharedCrawler):
            active = await crawler.get()
            result = await active.arun(url, config=run_cfg)
        elif crawler is not None:
            result = await crawler.arun(url, config=run_cfg)
        else:
            async with AsyncWebCrawler(config=BrowserConfig(
                headless=True,
                enable_stealth=True,
                java_script_enabled=True,
                verbose=False,
            )) as one_off:
                result = await one_off.arun(url, config=run_cfg)
    if not result.success:
        raise RuntimeError(result.error_message or "crawl4ai crawl failed")

    html = getattr(result, "html", None) or getattr(result, "cleaned_html", None) or ""
    markdown = getattr(result, "markdown", "") or ""
    if hasattr(markdown, "fit_markdown"):
        markdown = markdown.fit_markdown or ""
    text = getattr(result, "text", "") or _strip_noise(html)
    final_url = getattr(result, "url", None) or url
    title = _extract_title(html, final_url)
    images = _extract_image_urls(html, final_url)
    return PageBundle(
        url=url,
        final_url=final_url,
        title=title,
        html=html,
        markdown=_clean_text(markdown),
        text=_clean_text(text),
        image_urls=images,
    )


# Checked in tiers, strongest first. A generic single-tier scan picked up
# "Subscribe" from a newsletter-signup widget near the top of the page
# instead of the real buy-box near the bottom — these phrases only show up
# elsewhere on the page (nav, footer, newsletter forms) far less often than
# "add to cart" / "sold out" do, which are near-exclusively buy-box text.
STRONG_BUY_BOX_MARKERS = ("add to cart", "add-to-cart", "sold out", "buy now")
WEAK_BUY_BOX_MARKERS = ("out of stock", "in stock", "subscribe", "one-time purchase", "one time purchase")


def _buy_box_html_snippet(html: str, total_budget: int = 4500, window: int = 1500) -> str:
    """A plain html[:N] truncation only ever sees whatever happens to be
    first in the document — on a real page that's nav/menu/header markup,
    not the buy-box. Checked directly against a page that was coming back
    "unknown" stock: "Add to cart"/"Sold out" sat at the 93% mark of a
    283KB document, so no truncation-from-the-top budget was ever going to
    reach it.

    A single window around the first marker also under-serves the offers
    array: a page with a separate "Subscribe & Save" buy-box elsewhere in
    the DOM from the "One-time purchase" one would only ever show the LLM
    whichever came first, so it could never report the other as a distinct
    offer no matter how the prompt is worded. Collect a window around EVERY
    strong-marker occurrence (deduping overlapping windows) up to a total
    budget, and only fall back to weak markers / top-of-document when no
    strong markers exist at all."""
    lowered = html.lower()

    def _windows_for(markers: tuple[str, ...]) -> list[tuple[int, int]]:
        hits = sorted({idx for marker in markers for idx in _find_all(lowered, marker)})
        spans: list[tuple[int, int]] = []
        for idx in hits:
            start = max(0, idx - window // 3)
            end = min(len(html), start + window)
            if spans and start <= spans[-1][1]:
                spans[-1] = (spans[-1][0], max(spans[-1][1], end))
            else:
                spans.append((start, end))
        return spans

    spans = _windows_for(STRONG_BUY_BOX_MARKERS) or _windows_for(WEAK_BUY_BOX_MARKERS)
    if not spans:
        return html[:window]

    parts = []
    used = 0
    for start, end in spans:
        if used >= total_budget:
            break
        chunk = html[start:min(end, start + (total_budget - used))]
        parts.append(chunk)
        used += len(chunk)
    return "\n...\n".join(parts)


def _find_all(haystack: str, needle: str) -> list[int]:
    indexes = []
    start = 0
    while True:
        idx = haystack.find(needle, start)
        if idx == -1:
            break
        indexes.append(idx)
        start = idx + len(needle)
    return indexes


def _prompt_for_product(bundle: PageBundle) -> str:
    # Groq's on_demand tier caps this model at 8000 tokens/request (TPM). The
    # old budget here (16000+12000+12000 chars of html+markdown+text, plus a
    # duplicated image list) routinely landed at ~9000-9500 requested tokens
    # and got hard-rejected with a 413 on any product page with a longer
    # description or a bulkier buy-box — those pages never got a product
    # row at all, just silently piled up in Unverified. Markdown is already
    # crawl4ai's boilerplate-stripped, information-dense view of the page,
    # so it carries most of the weight here; text and raw HTML are kept only
    # as thin supplements (HTML in particular tokenizes far worse than
    # markdown per character, being mostly tags/attributes, so it stays
    # smallest — just enough to catch buy-box state markdown conversion
    # sometimes drops, e.g. a disabled/enabled purchase button).
    preview_markdown = bundle.markdown[:8000]
    preview_text = bundle.text[:2000]
    preview_html = _buy_box_html_snippet(bundle.html)
    preview_images = "\n".join(bundle.image_urls[:12])
    return textwrap.dedent(
        f"""
        You are a strict ecommerce extraction engine.

        Use ONLY the evidence in the page bundle. Do not hallucinate. If a field is not visible or not supported by the page, return null.
        Return JSON only, no markdown, no explanation.

        Required fields:
        - is_product_page
        - product_name
        - product_url
        - description
        - offers
        - image_urls

        Rules:
        - is_product_page: true ONLY if this page is the detail page of one specific purchasable product (a single item with its own price and a way to buy it). false for category/collection/listing pages, search results, blog posts, articles, property or real-estate listings, informational pages, and error or bot-check pages. When false, return offers as [].
        - product_name: the visible product title or the strongest title evidence. If unavailable, null.
        - description: short visible product description. If unavailable, null.
        - offers: an array with ONE ENTRY PER DISTINCT PURCHASABLE OPTION visible on the page — every size, color, bundle/pack size, plan, and every "one-time purchase" vs "subscribe & save"/"monthly"/whatever-this-particular-site-calls-it option, each as its own array entry. Do not merge them and do not decide which one is "the" price — list all of them. If the page only has one way to buy, return an array with exactly one entry. Each entry is an object with:
            - raw_label: the exact visible wording for this option (e.g. "Subscribe & Save", "One-time purchase", "Small", "3-Pack", "Monthly"). Use the site's own words verbatim. null only if the page truly shows just one unlabeled option.
            - price: the numeric price for that specific option. Required — skip the entry if you cannot find a price for it.
            - compare_at_price: a struck-through/original/list price shown next to this option's price, if any; otherwise null.
            - currency: the ISO 4217 code of that price's currency (e.g. "USD", "GBP", "EUR", "INR") as shown by its symbol or code on the page; null if the page doesn't make it clear.
            - availability: "in stock", "out of stock", or "unknown" for that specific option (a disabled/greyed-out option with no working purchase action is "out of stock"; a clickable one is "in stock").
        - image_urls: use the provided image URLs that are actually product images. Return a list of absolute URLs. If none, use [].

        Product URL:
        {bundle.final_url}

        Page title:
        {bundle.title}

        Markdown (primary source — cleaned, boilerplate-stripped page content):
        {preview_markdown}

        Visible text (supplementary):
        {preview_text}

        Raw HTML snippet (supplementary — may catch buy-box button state the above missed):
        {preview_html}

        Extracted image URLs (use these to pick the product image):
        {preview_images}
        """
    ).strip()


def _normalize_offers_field(raw_offers: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_offers, list):
        return []
    normalized = []
    for idx, entry in enumerate(raw_offers):
        if not isinstance(entry, dict):
            continue
        offer = _normalize_offer(
            entry.get("raw_label"),
            entry.get("price"),
            entry.get("compare_at_price"),
            currency=entry.get("currency"),
            # LLM output says "availability"; offers already normalized by
            # the JSON-LD/catalog tiers say "availability_raw". Reading only
            # the former reset every JSON-LD product's stock to "unknown".
            availability=entry.get("availability", entry.get("availability_raw")),
            is_default=(idx == 0),
        )
        if offer:
            normalized.append(offer)
    return normalized


def result_has_price(result: dict[str, Any] | None) -> bool:
    """The bar for saving a result as a Product: at least one offer with a
    real price. Anything less (a blog post, a listing page, a .css file the
    discovery crawl let through, an LLM that found nothing) goes to
    Unverified instead of the catalog, where it used to land with a null
    price under the page title."""
    return bool(result) and any(
        isinstance(o, dict) and o.get("price") is not None for o in result.get("offers") or []
    )


_PRICE_SIGNAL_RE = re.compile(
    r"[$£€¥₹₩₽₺₪฿₫₱]\s?\d"
    r"|\d[\d.,]*\s?(?:[$£€¥₹₩₽₺₪฿₫₱]|zł|kr|Kč|Ft|lei)"
    r"|\b(?:USD|EUR|GBP|AUD|CAD|NZD|INR|JPY|CNY|CHF|SEK|NOK|DKK|PLN|AED|SAR|SGD|HKD|ZAR|BRL|MXN|PKR|Rs\.?)\s?\d"
    r"|\d\s?(?:USD|EUR|GBP|AUD|CAD|INR|PKR)\b",
    re.IGNORECASE,
)


def _has_price_signal(bundle: PageBundle) -> bool:
    """Cheap pre-check before paying for an LLM call: a product page shows
    a price somewhere. Pages with no currency-looking amount at all (policy
    pages, blog posts, stray assets) are rejected without the ~2,300-token
    Groq request."""
    return bool(_PRICE_SIGNAL_RE.search(bundle.text) or _PRICE_SIGNAL_RE.search(bundle.markdown))


def _price_appears_on_page(price: float, haystack: str) -> bool:
    whole = int(round(price * 100)) // 100
    cents = int(round(price * 100)) % 100
    candidates = {f"{price:.2f}", f"{price:,.2f}", f"{whole},{cents:02d}", f"{whole:,}".replace(",", ".") + f",{cents:02d}"}
    if cents == 0:
        candidates |= {str(whole), f"{whole:,}", f"{whole:,}".replace(",", ".")}
    return any(
        re.search(r"(?<![\d.,])" + re.escape(c) + r"(?![\d]|[.,]\d)", haystack) for c in candidates
    )


def _verify_llm_offers(offers: list[dict[str, Any]], bundle: PageBundle) -> list[dict[str, Any]]:
    """Drops any LLM-reported offer whose price (or compare-at price) can't
    be found written on the page — the model is told not to invent numbers,
    but nothing checked. A dropped compare-at just loses the discount; a
    dropped price drops the offer."""
    haystack = " ".join((bundle.text, bundle.markdown, bundle.html))
    verified = []
    for offer in offers:
        if not _price_appears_on_page(offer["price"], haystack):
            continue
        if offer.get("compare_at_price") is not None and not _price_appears_on_page(offer["compare_at_price"], haystack):
            offer = {**offer, "compare_at_price": None}
        verified.append(offer)
    if verified and not any(o.get("is_default") for o in verified):
        verified[0] = {**verified[0], "is_default": True}
    return verified


def _validate_payload(payload: dict[str, Any], bundle: PageBundle, *, verify_prices: bool = False) -> dict[str, Any]:
    image_urls = payload.get("image_urls")
    if not isinstance(image_urls, list):
        image_urls = []
    image_urls = [str(item) for item in image_urls if isinstance(item, (str, int, float))]
    if not image_urls:
        image_urls = bundle.image_urls[:6]

    offers = _normalize_offers_field(payload.get("offers"))
    if not offers:
        # Defensive: tolerate an older-shaped payload (single scalar price)
        # so this doesn't silently drop a result if any caller still sends
        # one — but never require it, offers is the source of truth now.
        legacy = _normalize_offer(
            None,
            payload.get("price"),
            payload.get("original_price") or (payload.get("discounted_price") and payload.get("price")),
            availability=payload.get("stock_status"),
            is_default=True,
        )
        if legacy:
            offers = [legacy]
    if verify_prices:
        offers = _verify_llm_offers(offers, bundle)

    headline = _derive_headline_from_offers(offers)

    normalized = {
        "product_name": payload.get("product_name") or bundle.title or None,
        "product_url": payload.get("product_url") or bundle.final_url,
        "description": payload.get("description") or None,
        "offers": offers,
        "image_urls": image_urls,
        **headline,
    }
    if normalized["product_name"] is None:
        normalized["product_name"] = bundle.title
    return normalized


def _extract_json_from_response(text: str) -> dict[str, Any]:
    text = (text or "").strip()
    if not text:
        return {}
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return {}
    return json.loads(text[start : end + 1])


def _repair_jsonld(text: str) -> str:
    """Some Shopify (Liquid-templated) themes emit GTIN/SKU/MPN as bare
    numeric literals with a leading zero, e.g. "gtin12": 022600200048 —
    invalid JSON (leading zeros aren't allowed in numbers), and json.loads
    rejects the entire block over it, killing structured extraction for the
    whole page and forcing a fallback to the much less reliable LLM path.
    Quoting them is safe: these are identifiers, never used numerically."""
    return re.sub(r'("(?:gtin\d*|sku|mpn)"\s*:\s*)(0\d+)(?=\s*[,}])', r'\1"\2"', text)


_STRIKETHROUGH_PRICE_TYPES = ("strikethroughprice", "listprice", "msrp", "srp", "regularprice")


def _jsonld_type_is(node: dict[str, Any], *types: str) -> bool:
    node_type = node.get("@type", "")
    node_types = node_type if isinstance(node_type, list) else [node_type]
    return any(str(t).split("/")[-1] in types for t in node_types)


def _price_from_specification(entry: dict[str, Any]) -> tuple[Any, Any, Any]:
    """schema.org lets an Offer carry its price only inside priceSpecification
    (a dict or list of UnitPriceSpecification), which is also where Google's
    recommended sale markup puts the struck-through "was" price (priceType
    StrikethroughPrice / ListPrice). Returns (price, compare_at, currency)."""
    specs = entry.get("priceSpecification")
    specs = specs if isinstance(specs, list) else [specs]
    price = compare_at = currency = None
    for spec in specs:
        if not isinstance(spec, dict):
            continue
        price_type = str(spec.get("priceType") or "").split("/")[-1].lower()
        if price_type in _STRIKETHROUGH_PRICE_TYPES:
            compare_at = compare_at if compare_at is not None else spec.get("price")
        elif price is None:
            price = spec.get("price")
        currency = currency or spec.get("priceCurrency")
    return price, compare_at, currency


def _offer_entries_from_jsonld(offers_field: Any, variant_label: str | None = None) -> list[dict[str, Any]]:
    """A schema.org `offers` value can be a single Offer, a list of Offers
    (one per variant/plan — a store with a subscription option and a
    one-time option typically emits two entries here), or an AggregateOffer
    (a price *range* across variants, via lowPrice/highPrice/offerCount,
    with no single canonical "the" price). Reading only offers[0] — the
    previous behaviour — silently drops every variant/plan but the first.
    This walks all of them and returns every offer found, unclassified.
    `variant_label` names offers that come from a ProductGroup variant."""
    entries = offers_field if isinstance(offers_field, list) else [offers_field]
    parsed: list[dict[str, Any]] = []
    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            continue
        label = entry.get("name") or variant_label or entry.get("sku")
        spec_price, spec_compare, spec_currency = _price_from_specification(entry)
        currency = entry.get("priceCurrency") or spec_currency
        availability = entry.get("availability")
        low, high = entry.get("lowPrice"), entry.get("highPrice")
        if _jsonld_type_is(entry, "AggregateOffer") or (low is not None and high is not None):
            if low is None and high is None and isinstance(entry.get("offers"), list):
                # An AggregateOffer that nests the real per-variant Offers.
                parsed.extend(_offer_entries_from_jsonld(entry["offers"], variant_label))
                continue
            count = entry.get("offerCount")
            suffix = f" of {count} options" if count else ""
            low_offer = _normalize_offer(
                label or f"Lowest{suffix}", low if low is not None else entry.get("price"),
                currency=currency, availability=availability, is_default=(idx == 0),
            )
            if low_offer:
                parsed.append(low_offer)
            if high is not None and _safe_float(high) != _safe_float(low):
                high_offer = _normalize_offer(
                    label or f"Highest{suffix}", high, currency=currency, availability=availability,
                )
                if high_offer:
                    parsed.append(high_offer)
        else:
            price = entry.get("price")
            if price is None:
                price = spec_price
            offer = _normalize_offer(
                label, price, spec_compare, currency=currency, availability=availability, is_default=(idx == 0),
            )
            if offer:
                parsed.append(offer)
    return parsed


def _iter_jsonld_nodes(data: Any):
    """Top-level JSON-LD nodes, unwrapped. WooCommerce/Yoast/Rank Math emit
    {"@context": ..., "@graph": [BreadcrumbList, Product, ...]} — reading
    only the outer object (the previous behaviour) found no Product on every
    such store and sent all of them to the slow, costly render + LLM path.
    Also follows WebPage/ItemPage mainEntity. Deliberately not a deep
    recursion: nested Products are usually "related products" widgets."""
    if isinstance(data, list):
        for item in data:
            yield from _iter_jsonld_nodes(item)
        return
    if not isinstance(data, dict):
        return
    if "@graph" in data:
        yield from _iter_jsonld_nodes(data["@graph"])
        return
    yield data
    main_entity = data.get("mainEntity")
    if isinstance(main_entity, (dict, list)):
        yield from _iter_jsonld_nodes(main_entity)


def _jsonld_images(node: dict[str, Any], url: str) -> list[str]:
    image = node.get("image")
    raw: list[Any] = image if isinstance(image, list) else [image]
    found = []
    for img in raw:
        if isinstance(img, dict):
            img = img.get("url") or img.get("contentUrl")
        if isinstance(img, str) and img:
            found.append(urljoin(url, img))
    return found


_JSONLD_SCRIPT_RE = re.compile(r"<script[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.DOTALL | re.IGNORECASE)


def extract_product_jsonld(html: str, url: str) -> dict[str, Any] | None:
    name = None
    description = None
    image_urls: list[str] = []
    product_url = None
    all_offers: list[dict[str, Any]] = []
    found_product = False

    def add_offers(new_offers: list[dict[str, Any]]) -> None:
        if new_offers and all_offers:
            new_offers = [{**o, "is_default": False} for o in new_offers]
        all_offers.extend(new_offers)

    for script in _JSONLD_SCRIPT_RE.findall(html):
        try:
            data = json.loads(script.strip())
        except Exception:
            try:
                data = json.loads(_repair_jsonld(script.strip()))
            except Exception:
                continue

        for item in _iter_jsonld_nodes(data):
            if not _jsonld_type_is(item, "Product", "IndividualProduct", "ProductGroup", "ProductModel"):
                continue

            found_product = True
            name = name or item.get("name")
            description = description or item.get("description")
            product_url = product_url or item.get("url")
            for absolute in _jsonld_images(item, url):
                if absolute not in image_urls:
                    image_urls.append(absolute)

            # Every Product block on the page (some themes emit one per
            # variant/color instead of one Product with multiple offers)
            # contributes its offers — nothing after the first is discarded.
            add_offers(_offer_entries_from_jsonld(item.get("offers", {})))

            # ProductGroup (Google's variant markup): each hasVariant entry
            # is a Product with its own offers, labeled by the variant's name.
            variants = item.get("hasVariant")
            for variant in variants if isinstance(variants, list) else [variants]:
                if isinstance(variant, dict):
                    add_offers(_offer_entries_from_jsonld(variant.get("offers", {}), variant.get("name") or variant.get("sku")))

    if not found_product:
        return None

    headline = _derive_headline_from_offers(all_offers)
    return {
        "product_name": name,
        "product_url": product_url or url,
        "description": description,
        "offers": all_offers,
        "image_urls": image_urls,
        **headline,
    }


class NoProductDataError(RuntimeError):
    """The page was fetched fine but isn't a product with a price (or its
    price couldn't be verified). Lands the URL in Unverified with this
    message as the reason."""


def _jsonld_is_sufficient(jsonld_result: dict[str, Any] | None) -> bool:
    return bool(jsonld_result and jsonld_result.get("product_name") and jsonld_result.get("offers"))


async def extract_product(
    url: str,
    *,
    model_key: str | None = None,
    asset_id: int | None = None,
    crawler: "SharedCrawler | None" = None,
) -> dict[str, Any]:
    """Extracts one product page. The returned `product_url` is always the
    `url` passed in — the product's identity across runs. Letting it come
    from the page (JSON-LD `url`, the LLM's answer, the post-redirect URL)
    made the same product's key drift between runs, which breaks change
    detection and delisting. `confidence_flag` is True only for structured
    sources (store catalog feed / JSON-LD), False for LLM reads."""
    result = await _extract_product(url, model_key=model_key, asset_id=asset_id, crawler=crawler)
    result["product_url"] = url
    result["confidence_flag"] = result.get("source_model") in ("shopify-json", "json-ld")
    return result


async def _extract_product(
    url: str,
    *,
    model_key: str | None = None,
    asset_id: int | None = None,
    crawler: "SharedCrawler | None" = None,
) -> dict[str, Any]:
    # Tier 0: a store's own native catalog feed (currently: Shopify's public
    # /products.json), pre-fetched by discover_product_urls for this exact
    # store. No render, no LLM call — the store already told us every
    # variant and price directly.
    base = _normalize_site_url(url)
    cached_catalog = _SHOPIFY_CACHE.get(base)
    if cached_catalog and (time.time() - cached_catalog[0]) < _CATALOG_CACHE_TTL_SECONDS:
        preloaded = cached_catalog[1].get(url)
        if preloaded:
            return dict(preloaded)

    # Tier 1: plain HTTP, no browser. Works whenever the page's structured
    # data (JSON-LD) is server-rendered, which covers most stores that have
    # it at all.
    bundle = await _try_static_fetch(url)
    jsonld_result = extract_product_jsonld(bundle.html, bundle.final_url) if bundle else None

    # Tier 2: only pay for a real rendered page when the cheap tiers didn't
    # already give us a usable, complete answer (no bundle at all, or no
    # structured offers on the static HTML — e.g. a JS-rendered SPA product
    # page, or a bot-check interstitial instead of the real page).
    if not _jsonld_is_sufficient(jsonld_result):
        static_bundle = bundle
        try:
            bundle = await render_page(url, crawler=crawler)
        except Exception:
            # A failed render (timeout, crawl4ai's own bot heuristics) isn't
            # fatal when the plain fetch already got a usable page.
            if static_bundle is None:
                raise
            bundle = static_bundle
        else:
            rendered_jsonld = extract_product_jsonld(bundle.html, bundle.final_url)
            if rendered_jsonld:
                jsonld_result = rendered_jsonld
            # A render can also come back poorer than the plain fetch (seen
            # live: overlay removal ate a page's whole price list). Keep
            # whichever version actually shows a price.
            if static_bundle is not None and not _has_price_signal(bundle) and _has_price_signal(static_bundle):
                bundle = static_bundle

    if _jsonld_is_sufficient(jsonld_result):
        validated = _validate_payload(jsonld_result, bundle)
        validated["source_model"] = "json-ld"
        validated["bundle_title"] = bundle.title
        validated["final_url"] = bundle.final_url
        return validated

    if not _has_price_signal(bundle):
        raise NoProductDataError("No price shown on page")

    model_name = _normalized_model_name(model_key)

    usage_today = count_usage("groq", since_iso=datetime.utcnow().strftime("%Y-%m-%d"), asset_id=asset_id)
    if usage_today >= MAX_GROQ_PER_DAY:
        raise RuntimeError("Groq daily quota cap reached for this project")

    prompt = _prompt_for_product(bundle)
    client = Groq(api_key=os.environ["GROQ_API_KEY"])

    def _call_once() -> Any:
        log_usage("groq", model_name, asset_id=asset_id, product_url=url, kind="extract")
        acquire_groq_slot()
        return client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": "You output only valid JSON and nothing else."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.1,
            top_p=1,
            max_completion_tokens=2048,
            response_format={"type": "json_object"},
        )

    # Even with a trimmed prompt, several concurrent extractions (semaphore=3
    # in main.py) can still stack up against Groq's per-minute token cap on
    # the on_demand tier — that's what produced the batch of simultaneous
    # 413/rate_limit_exceeded errors. Those are transient (the limit resets
    # each minute), so back off and retry a couple times before giving up
    # and marking the URL unverified.
    for attempt in range(3):
        try:
            response = await asyncio.to_thread(_call_once)
            break
        except Exception as exc:
            message = str(exc).lower()
            is_rate_limited = "rate_limit" in message or "tokens per minute" in message or "429" in message or "413" in message
            if not is_rate_limited or attempt == 2:
                raise
            await asyncio.sleep(20 * (attempt + 1))

    raw = response.choices[0].message.content or "{}"
    payload = _extract_json_from_response(raw)
    if payload.get("is_product_page") is False:
        raise NoProductDataError("Not a product page")
    result = _validate_payload(payload, bundle, verify_prices=True)
    if payload.get("offers") and not result["offers"]:
        raise NoProductDataError("LLM-reported price not found on page")
    result["source_model"] = model_name
    result["bundle_title"] = bundle.title
    result["final_url"] = bundle.final_url
    return result


@dataclass
class Discovery:
    urls: list[str]
    # True when the store had more product URLs than the per-store cap and
    # the list was cut short — callers must not treat an unseen product as
    # removed from the store in that case.
    truncated: bool
    # "shopify" | "product-sitemap" | "sitemap" | "crawl"
    source: str


async def discover_products(site_url: str, *, limit: int | None = None) -> Discovery:
    limit = limit or settings.module1_max_products
    base = _normalize_site_url(site_url)

    # Tier 0: if this is a Shopify store, its /products.json feed IS the
    # complete, authoritative product list — skip sitemap/crawl heuristics
    # entirely (which can under-count JS-rendered or paginated collection
    # pages) and cache the fetched data so extract_product doesn't refetch
    # or re-render anything for these URLs.
    shopify_catalog = await _get_shopify_catalog_cached(base)
    if shopify_catalog:
        urls = list(shopify_catalog.keys())
        return Discovery(urls[:limit], len(urls) > limit, "shopify")

    # Tier 1: sitemaps. When the site splits out a product sitemap
    # (WordPress/WooCommerce, BigCommerce, Yoast, Rank Math, ...), its URLs
    # are products by definition, so they skip the URL-shape heuristic —
    # which both lets junk through and wrongly rejects real products whose
    # slug happens to contain "about", "account", "shipping", ...
    sitemap_urls, trusted = await _discover_from_sitemaps(base)
    source = "product-sitemap" if trusted else "sitemap"
    if not sitemap_urls:
        sitemap_urls = await _discover_from_homepage(base)
        source = "crawl"

    filtered: list[str] = []
    seen: set[str] = set()
    truncated = False

    def take(candidates: list[str], *, trusted_source: bool) -> None:
        nonlocal truncated
        for url in candidates:
            normalized = _clean_url(url, base)
            if not normalized or normalized in seen or _is_asset_url(normalized):
                continue
            if not trusted_source and not _looks_like_product_url(normalized, base):
                continue
            if len(filtered) >= limit:
                truncated = True
                return
            seen.add(normalized)
            filtered.append(normalized)

    take(sitemap_urls, trusted_source=trusted)

    # If the sitemap yielded too few products, do a deep crawl to find more
    if len(filtered) < 10 and not truncated:
        take(await _discover_from_homepage(base, max_pages=30), trusted_source=False)
        if source != "crawl" and len(filtered) >= 10:
            source = "crawl"
    return Discovery(filtered, truncated, source)


async def discover_product_urls(site_url: str, *, limit: int | None = None) -> list[str]:
    return (await discover_products(site_url, limit=limit)).urls


def _normalize_site_url(site_url: str) -> str:
    parsed = urlparse(site_url if "://" in site_url else f"https://{site_url}")
    return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")


def _clean_url(url: str, base: str) -> str | None:
    if not url:
        return None
    absolute = urljoin(base + "/", url.strip())
    parsed = urlparse(absolute)
    base_netloc = urlparse(base).netloc.replace("www.", "")
    parsed_netloc = parsed.netloc.replace("www.", "")
    if parsed_netloc != base_netloc:
        return None
    absolute = absolute.split("#", 1)[0].rstrip("/")
    return absolute


def _looks_like_product_url(url: str, base: str) -> bool:
    parsed = urlparse(url)
    path = parsed.path.lower()
    if _is_asset_url(url):
        return False
    if any(part in path for part in EXCLUDE_PATH_PARTS):
        return False
    if parsed.query and any(key in parsed.query.lower() for key in ("sort=", "page=", "filter=")):
        return False
    positive = (
        "/product" in path,
        "/products/" in path,
        "product-" in path,
        "shop/" in path,
        "/p/" in path,
        "/item/" in path,
        "/collections/" not in path and len(path.rstrip("/").split("/")[-1]) > 12,
    )
    if any(positive):
        return True
    slug = path.rstrip("/").split("/")[-1]
    if len(slug) >= 8 and not any(bad in slug for bad in ("blog", "collection", "page", "policy", "cart", "search", "agent", "sitemap")):
        return True
    return False


def _is_asset_url(url: str) -> bool:
    path = urlparse(url).path.lower()
    return any(path.endswith(ext) for ext in EXCLUDE_EXTENSIONS) or any(
        part in path for part in ("/static/", "/assets/", "/wp-content/", "/wp-includes/", "/wp-json/", "/cdn-cgi/")
    )


_NON_PRODUCT_SITEMAP_MARKERS = (
    "product_cat", "product-cat", "product_tag", "product-tag", "product_brand", "product-brand",
    "taxonom", "categor", "attribute",
)


def _is_product_sitemap(sitemap_url: str) -> bool:
    """wp-sitemap-posts-product-1.xml, product-sitemap.xml,
    sitemap_products_1.xml, xmlsitemap.php?type=products — but not
    wp-sitemap-taxonomies-product_cat-1.xml (category pages)."""
    lower = sitemap_url.lower()
    return "product" in lower and not any(marker in lower for marker in _NON_PRODUCT_SITEMAP_MARKERS)


async def _discover_from_sitemaps(base: str) -> tuple[list[str], bool]:
    """Returns (page URLs, trusted). Walks sitemap indexes down to their
    leaf sitemaps; if any leaf is a product sitemap, only product sitemaps
    are read and the result is `trusted` (every URL is a product page).
    Otherwise every leaf is read and the caller filters by URL shape."""
    candidates = [f"{base}/robots.txt", f"{base}/sitemap.xml", f"{base}/sitemap_index.xml"]
    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=30) as client:
        sitemap_queue: list[str] = []
        for candidate in candidates:
            try:
                resp = await client.get(candidate)
            except Exception:
                continue
            if resp.status_code >= 400:
                continue
            if candidate.endswith("robots.txt"):
                for line in resp.text.splitlines():
                    if line.lower().startswith("sitemap:"):
                        sitemap_queue.append(line.split(":", 1)[1].strip())
            else:
                sitemap_queue.append(candidate)
        if not sitemap_queue:
            return [], False

        seen_sitemaps: set[str] = set()
        leaves: dict[str, list[str]] = {}

        async def walk(sitemap_url: str, depth: int = 0) -> None:
            if sitemap_url in seen_sitemaps or depth > 4:
                return
            seen_sitemaps.add(sitemap_url)
            try:
                resp = await client.get(sitemap_url)
            except Exception:
                return
            if resp.status_code >= 400 or not resp.text.strip():
                return
            try:
                root = ET.fromstring(resp.text.strip())
            except ET.ParseError:
                return
            locs = [node.text.strip() for node in root.iter() if node.tag.lower().endswith("loc") and node.text]
            if root.tag.lower().endswith("sitemapindex"):
                for child in locs:
                    await walk(child, depth + 1)
            else:
                leaves[sitemap_url] = locs

        for sitemap_url in sitemap_queue:
            await walk(sitemap_url)

    product_leaves = [url for url in leaves if _is_product_sitemap(url)]
    chosen = product_leaves or list(leaves)
    urls: list[str] = []
    seen_urls: set[str] = set()
    for leaf in chosen:
        for loc in leaves[leaf]:
            clean = _clean_url(loc, base)
            if clean and clean not in seen_urls:
                seen_urls.add(clean)
                urls.append(clean)
    return urls, bool(product_leaves)


async def _discover_from_homepage(base: str, max_pages: int = 50) -> list[str]:
    urls: list[str] = []
    seen_urls = set()
    queue = [base]
    visited_count = 0
    
    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=15) as client:
        while queue and visited_count < max_pages:
            current = queue.pop(0)
            if current in seen_urls:
                continue
            seen_urls.add(current)
            visited_count += 1
            
            try:
                resp = await client.get(current)
                if resp.status_code >= 400:
                    continue
                html = resp.text
            except Exception:
                continue
                
            hrefs = re.findall(r'href=["\']([^"\']+)["\']', html, re.I | re.S)
            for href in hrefs:
                clean = _clean_url(href, base)
                if not clean or clean in seen_urls:
                    continue
                
                # Check if it looks like a product
                if _looks_like_product_url(clean, base):
                    if clean not in urls:
                        urls.append(clean)
                else:
                    # It's not a product. If it's a collection or category, let's explore it to find products.
                    # We only explore up to max_pages to prevent infinite crawling.
                    if len(queue) < 500:
                        queue.append(clean)
                        
    return urls
