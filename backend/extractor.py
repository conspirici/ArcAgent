from __future__ import annotations

import asyncio
import json
import os
import re
import textwrap
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from crawl4ai import AsyncWebCrawler, BrowserConfig, CacheMode, CrawlerRunConfig
from groq import Groq

from backend.db import count_usage, log_usage

USER_AGENT = "ArcAgent/1.0 (+https://localhost)"
DEFAULT_MODEL = os.getenv("GROQ_TEXT_MODEL", "llama-3.3-70b-versatile")
MAX_GROQ_PER_DAY = int(os.getenv("GROQ_MAX_CALLS_PER_DAY", "500"))

EXCLUDE_PATH_PARTS = (
    "blog",
    "blogs",
    "article",
    "articles",
    "news",
    "page/",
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
    "collections",
    "collection",
    "category",
    "tag",
)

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
    ".gif",
    ".svg",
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
        "llama": "llama-3.3-70b-versatile",
        "llama-3.3-70b-versatile": "llama-3.3-70b-versatile",
        "gpt-oss": "openai/gpt-oss-120b",
        "openai/gpt-oss-120b": "openai/gpt-oss-120b",
    }
    return mapping.get(model_key.lower(), model_key)


def _clean_text(text: str) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text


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


async def render_page(url: str) -> PageBundle:
    browser_cfg = BrowserConfig(
        headless=True,
        enable_stealth=True,
        java_script_enabled=True,
        verbose=False,
    )
    run_cfg = CrawlerRunConfig(
        cache_mode=CacheMode.BYPASS,
        wait_until="domcontentloaded",
        page_timeout=60000,
        delay_before_return_html=2.0,
        remove_overlay_elements=True,
        excluded_tags=["script", "style", "noscript", "template"],
        verbose=False,
    )
    async with AsyncWebCrawler(config=browser_cfg) as crawler:
        result = await crawler.arun(url, config=run_cfg)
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


def _prompt_for_product(bundle: PageBundle) -> str:
    preview_html = bundle.html[:16000]
    preview_markdown = bundle.markdown[:12000]
    preview_text = bundle.text[:12000]
    preview_images = "\n".join(bundle.image_urls[:12])
    return textwrap.dedent(
        f"""
        You are a strict ecommerce extraction engine.

        Use ONLY the evidence in the page bundle. Do not hallucinate. If a field is not visible or not supported by the page, return null.
        Return JSON only, no markdown, no explanation.

        Required fields:
        - product_name
        - product_url
        - description
        - price
        - original_price
        - discounted_price
        - discount_percent
        - has_discount
        - stock_status
        - image_urls

        Rules:
        - product_name: the visible product title or the strongest title evidence. If unavailable, null.
        - description: short visible product description. If unavailable, null.
        - price: the current price as a number. If unavailable, null.
        - original_price: only if a discount is clearly shown; otherwise null.
        - discounted_price: only if a sale price is clearly shown; otherwise null.
        - discount_percent: only if a discount is clearly shown; otherwise null.
        - has_discount: true only if the page clearly shows a reduced sale price vs original price.
        - stock_status: one of "in stock", "out of stock", or "unknown".
        - image_urls: use the provided image URLs that are actually product images. Return a list of absolute URLs. If none, use [].

        Product URL:
        {bundle.final_url}

        Page title:
        {bundle.title}

        Visible text:
        {preview_text}

        Markdown:
        {preview_markdown}

        Clean HTML:
        {preview_html}

        Image URLs:
        {preview_images}
        """
    ).strip()


def _validate_payload(payload: dict[str, Any], bundle: PageBundle) -> dict[str, Any]:
    def as_float(value: Any) -> float | None:
        if value in (None, "", "null"):
            return None
        try:
            return float(str(value).replace("$", "").replace(",", "").strip())
        except Exception:
            return None

    def as_bool(value: Any) -> bool:
        return bool(value) if isinstance(value, bool) else str(value).lower() in {"1", "true", "yes"}

    image_urls = payload.get("image_urls")
    if not isinstance(image_urls, list):
        image_urls = []
    image_urls = [str(item) for item in image_urls if isinstance(item, (str, int, float))]
    if not image_urls:
        image_urls = bundle.image_urls[:6]

    normalized = {
        "product_name": payload.get("product_name") or bundle.title or None,
        "product_url": payload.get("product_url") or bundle.final_url,
        "description": payload.get("description") or None,
        "price": as_float(payload.get("price")),
        "original_price": as_float(payload.get("original_price")),
        "discounted_price": as_float(payload.get("discounted_price")),
        "discount_percent": as_float(payload.get("discount_percent")),
        "has_discount": as_bool(payload.get("has_discount")),
        "stock_status": (payload.get("stock_status") or "unknown").strip().lower(),
        "image_urls": image_urls,
    }
    if normalized["stock_status"] not in {"in stock", "out of stock", "unknown"}:
        normalized["stock_status"] = "unknown"
    if normalized["has_discount"] is False:
        normalized["original_price"] = None
        normalized["discounted_price"] = None
        normalized["discount_percent"] = None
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


async def extract_product(url: str, *, model_key: str | None = None, asset_id: int | None = None) -> dict[str, Any]:
    bundle = await render_page(url)
    model_name = _normalized_model_name(model_key)

    usage_today = count_usage("groq", since_iso=datetime.utcnow().strftime("%Y-%m-%d"), asset_id=asset_id)
    if usage_today >= MAX_GROQ_PER_DAY:
        raise RuntimeError("Groq daily quota cap reached for this project")

    prompt = _prompt_for_product(bundle)
    client = Groq(api_key=os.environ["GROQ_API_KEY"])

    def _call_once() -> Any:
        log_usage("groq", model_name, asset_id=asset_id, product_url=url, kind="extract")
        return client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": "You output only valid JSON and nothing else."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.1,
            top_p=1,
            max_completion_tokens=1024,
            response_format={"type": "json_object"},
        )

    response = await asyncio.to_thread(_call_once)
    raw = response.choices[0].message.content or "{}"
    payload = _extract_json_from_response(raw)
    result = _validate_payload(payload, bundle)
    result["source_model"] = model_name
    result["bundle_title"] = bundle.title
    result["final_url"] = bundle.final_url
    return result


async def discover_product_urls(site_url: str, *, limit: int = 200) -> list[str]:
    base = _normalize_site_url(site_url)
    urls = await _discover_from_sitemaps(base)
    if not urls:
        urls = await _discover_from_homepage(base)
    filtered = []
    seen = set()
    for url in urls:
        normalized = _clean_url(url, base)
        if not normalized or normalized in seen:
            continue
        if _looks_like_product_url(normalized, base):
            seen.add(normalized)
            filtered.append(normalized)
        if len(filtered) >= limit:
            break
    return filtered


def _normalize_site_url(site_url: str) -> str:
    parsed = urlparse(site_url if "://" in site_url else f"https://{site_url}")
    return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")


def _clean_url(url: str, base: str) -> str | None:
    if not url:
        return None
    absolute = urljoin(base + "/", url.strip())
    parsed = urlparse(absolute)
    if parsed.netloc != urlparse(base).netloc:
        return None
    absolute = absolute.split("#", 1)[0].rstrip("/")
    return absolute


def _looks_like_product_url(url: str, base: str) -> bool:
    parsed = urlparse(url)
    path = parsed.path.lower()
    if any(path.endswith(ext) for ext in EXCLUDE_EXTENSIONS):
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


async def _discover_from_sitemaps(base: str) -> list[str]:
    candidates = [f"{base}/robots.txt", f"{base}/sitemap.xml", f"{base}/sitemap_index.xml"]
    urls: list[str] = []
    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=30) as client:
        robot_text = None
        sitemap_queue: list[str] = []
        for candidate in candidates:
            try:
                resp = await client.get(candidate)
            except Exception:
                continue
            if resp.status_code >= 400:
                continue
            text = resp.text.strip()
            if candidate.endswith("robots.txt"):
                robot_text = text
                for line in text.splitlines():
                    if line.lower().startswith("sitemap:"):
                        sitemap_queue.append(line.split(":", 1)[1].strip())
            elif candidate.endswith(".xml"):
                sitemap_queue.append(candidate)
        if not sitemap_queue and robot_text is None:
            return []

        seen_sitemaps = set()
        seen_urls = set()

        async def crawl_sitemap(sitemap_url: str, depth: int = 0) -> None:
            if sitemap_url in seen_sitemaps or depth > 4:
                return
            seen_sitemaps.add(sitemap_url)
            try:
                resp = await client.get(sitemap_url)
            except Exception:
                return
            if resp.status_code >= 400:
                return
            text = resp.text.strip()
            if not text:
                return
            try:
                root = ET.fromstring(text)
            except ET.ParseError:
                return
            tag = root.tag.lower()
            if tag.endswith("sitemapindex"):
                for node in root.iter():
                    if node.tag.lower().endswith("loc") and node.text:
                        await crawl_sitemap(node.text.strip(), depth + 1)
            else:
                for node in root.iter():
                    if node.tag.lower().endswith("loc") and node.text:
                        clean = _clean_url(node.text.strip(), base)
                        if clean and clean not in seen_urls:
                            seen_urls.add(clean)
                            urls.append(clean)

        for sitemap_url in sitemap_queue:
            await crawl_sitemap(sitemap_url)
    return urls


async def _discover_from_homepage(base: str) -> list[str]:
    bundle = await render_page(base)
    hrefs = re.findall(r'href=["\']([^"\']+)["\']', bundle.html, re.I | re.S)
    urls: list[str] = []
    seen = set()
    for href in hrefs:
        clean = _clean_url(href, base)
        if clean and clean not in seen and _looks_like_product_url(clean, base):
            seen.add(clean)
            urls.append(clean)
    return urls
