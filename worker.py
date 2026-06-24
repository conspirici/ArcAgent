#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urljoin, urlparse

import httpx
from crawl4ai import AsyncWebCrawler, BrowserConfig, CacheMode, CrawlerRunConfig
from groq import Groq
from backend.logging_utils import configure_logging, get_logger
from backend.settings import settings
from backend.db import count_usage, log_usage

BASE_DIR = Path(__file__).resolve().parent
configure_logging(level=settings.log_level, stream=sys.stderr)
logger = get_logger("arcagent.worker")

DEFAULT_MODEL = "llama"
MODEL_MAP = {
    "llama": "llama-3.3-70b-versatile",
    "gpt-oss": "openai/gpt-oss-120b",
}
TOKEN_LIMITS = {
    "llama-3.3-70b-versatile": 12_000,
    "openai/gpt-oss-120b": 8_000,
}
RATE_LIMIT_PER_MINUTE = settings.groq_max_calls_per_minute
MAX_GROQ_PER_DAY = settings.groq_max_calls_per_day
_call_timestamps: list[float] = []

STRICT_PRODUCT_SCHEMA = {
    "description": "string|null",
    "price": "number|null",
    "original_price": "number|null",
    "discounted_price": "number|null",
    "discount_percent": "number|null",
    "has_discount": "boolean",
    "stock_status": '"in stock" | "out of stock" | "unknown"',
}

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
EXCLUDE_EXTENSIONS = (".md", ".txt", ".xml", ".json", ".csv", ".pdf", ".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg")


def can_make_request() -> bool:
    now = time.time()
    global _call_timestamps
    _call_timestamps = [ts for ts in _call_timestamps if now - ts < 60]
    return len(_call_timestamps) < RATE_LIMIT_PER_MINUTE


def wait_for_rate_limit() -> None:
    while not can_make_request():
        time.sleep(1)


def register_request() -> None:
    _call_timestamps.append(time.time())


async def crawl_page(url: str) -> dict[str, str]:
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
        excluded_tags=["script", "style", "noscript", "template"],
        remove_overlay_elements=True,
        verbose=False,
        screenshot=True,
        process_in_browser=True,
    )
    async with AsyncWebCrawler(config=browser_cfg) as crawler:
        result = await crawler.arun(url, config=run_cfg)
    if not result.success:
        raise RuntimeError(result.error_message or "crawl failed")
    markdown = getattr(result, "markdown", "") or ""
    if hasattr(markdown, "fit_markdown"):
        markdown = markdown.fit_markdown or ""
    html = getattr(result, "html", "") or getattr(result, "cleaned_html", "") or ""
    text = getattr(result, "text", "") or ""
    return {"html": html, "markdown": markdown, "text": text}


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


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
    return slug.replace("-", " ").replace("_", " ").title() if slug else fallback_url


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


def build_prompt(page_content: str, max_tokens: int) -> str:
    content_limit = max_tokens * 3
    if len(page_content) > content_limit:
        page_content = page_content[:content_limit] + "\n...[truncated]"
    return f"""You are an expert e-commerce product data extractor.

Given the HTML/markdown of a single product page, extract only the content fields and return only valid JSON.

Required JSON structure:
{{
  "description": "string|null",
  "price": number,
  "original_price": number|null,
  "discounted_price": number|null,
  "discount_percent": number|null,
  "has_discount": boolean,
  "stock_status": "in stock" | "out of stock" | "unknown"
}}

Rules:
1. Return JSON only. No markdown. No explanation. No extra keys.
2. price must be the current price as a plain number, or null if unavailable.
3. has_discount is true only if there is clear evidence of a lower sale price vs. a higher original price.
4. original_price, discounted_price, and discount_percent must be null unless a discount is clearly visible.
5. stock_status:
   - "in stock" if you see an active Add to cart/Buy now/Add to bag button, a quantity selector, or schema.org InStock.
   - "out of stock" if you see Sold out/Out of stock, a disabled purchase button, or schema.org OutOfStock.
   - "unknown" if the page does not give clear evidence.
6. Do not try to guess product name, product URL, or image URLs. Those are handled separately by the crawler.

Page content:
{page_content}

Strict schema:
{json.dumps(STRICT_PRODUCT_SCHEMA, indent=2)}

Output JSON only and match the schema exactly.
"""


def extract_json_from_response(text: str) -> Optional[dict[str, Any]]:
    text = re.sub(r"```json\s*", "", text or "")
    text = re.sub(r"```\s*", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    return json.loads(text[start : end + 1])


def call_groq(prompt: str, model_name: str, retries: int = 3) -> tuple[Optional[dict[str, Any]], str]:
    api_key = settings.groq_api_key or os.getenv("GROQ_API_KEY")
    if not api_key:
        raise ValueError("GROQ_API_KEY environment variable not set")
    client = Groq(api_key=api_key)
    last_raw = ""
    for attempt in range(retries):
        wait_for_rate_limit()
        try:
            register_request()
            completion = client.chat.completions.create(
                model=model_name,
                messages=[
                    {"role": "system", "content": "You are a JSON-only extraction assistant."},
                    {"role": "user", "content": prompt},
                ],
                temperature=0,
                max_completion_tokens=1024 if "llama" in model_name else 2048,
                top_p=1,
                response_format={"type": "json_object"},
            )
            raw = completion.choices[0].message.content or ""
            last_raw = raw
            parsed = extract_json_from_response(raw)
            if parsed is not None:
                return parsed, raw
        except Exception as exc:
            if "429" not in str(exc) and attempt == retries - 1:
                raise
            time.sleep(2 ** attempt if "429" not in str(exc) else 5)
    return None, last_raw


def repair_json(raw_text: str, model_name: str) -> Optional[dict[str, Any]]:
    api_key = settings.groq_api_key or os.getenv("GROQ_API_KEY")
    if not api_key:
        raise ValueError("GROQ_API_KEY environment variable not set")
    client = Groq(api_key=api_key)
    repair_prompt = f"""Fix the following text so it becomes valid JSON matching this schema exactly:
{json.dumps(STRICT_PRODUCT_SCHEMA, indent=2)}

Rules:
- Return JSON only.
- Do not add any extra keys.
- Use null for unknown values.
- If a field cannot be recovered, leave it null.

Broken text:
{raw_text}
"""
    wait_for_rate_limit()
    register_request()
    completion = client.chat.completions.create(
        model=model_name,
        messages=[
            {"role": "system", "content": "You output only valid JSON and nothing else."},
            {"role": "user", "content": repair_prompt},
        ],
        temperature=0,
        max_completion_tokens=512,
        top_p=1,
        response_format={"type": "json_object"},
    )
    raw = completion.choices[0].message.content or ""
    return extract_json_from_response(raw)


async def extract_product(url: str, model_key: str = DEFAULT_MODEL, asset_id: int | None = None) -> dict[str, Any]:
    page_data = await crawl_page(url)
    combined_content = f"{page_data['markdown']}\n\n{page_data['html']}"
    model_name = MODEL_MAP[model_key]
    token_limit = TOKEN_LIMITS[model_name]
    usage_today = count_usage(
        "groq",
        since_iso=datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="seconds"),
        asset_id=asset_id,
    )
    if usage_today >= MAX_GROQ_PER_DAY:
        raise RuntimeError("Groq daily quota cap reached for this project")
    prompt = build_prompt(combined_content, token_limit)
    result, raw = call_groq(prompt, model_name)
    if not result:
        if raw:
            result = repair_json(raw, model_name)
    if not result:
        result = {}

    defaults = {
        "price": None,
        "description": None,
        "has_discount": False,
        "original_price": None,
        "discounted_price": None,
        "discount_percent": None,
        "stock_status": "unknown",
    }
    for key, default in defaults.items():
        if key not in result or result[key] is None:
            result[key] = default

    if result.get("price") is not None:
        try:
            result["price"] = float(result["price"])
        except (ValueError, TypeError):
            result["price"] = None
    if result.get("discounted_price") is not None:
        try:
            result["discounted_price"] = float(result["discounted_price"])
        except (ValueError, TypeError):
            result["discounted_price"] = None

    if result.get("original_price") is not None:
        try:
            result["original_price"] = float(result["original_price"])
        except (ValueError, TypeError):
            result["original_price"] = None

    if result.get("discount_percent") is not None:
        try:
            result["discount_percent"] = float(result["discount_percent"])
        except (ValueError, TypeError):
            result["discount_percent"] = None

    result["product_url"] = url
    result["extraction_date"] = datetime.utcnow().isoformat()
    result["source_model"] = model_name
    result["status"] = "SUCCESS" if (result.get("price") is not None or result.get("description") is not None) else "FAILED"
    result["product_name"] = _extract_title(page_data["html"], url)
    result["image_urls"] = _extract_image_urls(page_data["html"], url)
    if not result.get("description"):
        cleaned_markdown = _clean_text(page_data["markdown"])
        result["description"] = cleaned_markdown[:500] if cleaned_markdown else None
    return result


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
    return absolute.split("#", 1)[0].rstrip("/")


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
    )
    if any(positive):
        return True
    slug = path.rstrip("/").split("/")[-1]
    return len(slug) >= 8 and not any(bad in slug for bad in ("blog", "collection", "page", "policy", "cart", "search", "agent", "sitemap"))


async def discover_product_urls(site_url: str, limit: int = 200) -> list[str]:
    base = _normalize_site_url(site_url)
    urls: list[str] = []
    async with httpx.AsyncClient(headers={"User-Agent": "ArcAgent/1.0"}, follow_redirects=True, timeout=30) as client:
        sitemap_queue: list[str] = []
        for candidate in (f"{base}/robots.txt", f"{base}/sitemap.xml", f"{base}/sitemap_index.xml"):
            try:
                resp = await client.get(candidate)
            except Exception:
                continue
            if resp.status_code >= 400:
                continue
            text = resp.text.strip()
            if candidate.endswith("robots.txt"):
                for line in text.splitlines():
                    if line.lower().startswith("sitemap:"):
                        sitemap_queue.append(line.split(":", 1)[1].strip())
            elif candidate.endswith(".xml"):
                sitemap_queue.append(candidate)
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
            try:
                root = ET.fromstring(resp.text.strip())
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
                        if clean and clean not in seen_urls and _looks_like_product_url(clean, base):
                            seen_urls.add(clean)
                            urls.append(clean)

        for sitemap_url in sitemap_queue:
            await crawl_sitemap(sitemap_url)

    if not urls:
        page = await crawl_page(base)
        hrefs = re.findall(r'href=["\']([^"\']+)["\']', page["html"], re.I | re.S)
        seen = set()
        for href in hrefs:
            clean = _clean_url(href, base)
            if clean and clean not in seen and _looks_like_product_url(clean, base):
                seen.add(clean)
                urls.append(clean)
            if len(urls) >= limit:
                break

    deduped: list[str] = []
    seen = set()
    for url in urls:
        if url not in seen:
            seen.add(url)
            deduped.append(url)
        if len(deduped) >= limit:
            break
    return deduped


def _write_output(data: Any, output: str | None) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if output:
        Path(output).write_text(text, encoding="utf-8")
    print(text)


def main() -> None:
    parser = argparse.ArgumentParser(description="ArcAgent worker")
    subparsers = parser.add_subparsers(dest="mode", required=True)

    discover_parser = subparsers.add_parser("discover")
    discover_parser.add_argument("--url", required=True)
    discover_parser.add_argument("--limit", type=int, default=200)
    discover_parser.add_argument("--output")

    extract_parser = subparsers.add_parser("extract")
    extract_parser.add_argument("--url", required=True)
    extract_parser.add_argument("--model", choices=["llama", "gpt-oss"], default=DEFAULT_MODEL)
    extract_parser.add_argument("--asset-id", type=int)
    extract_parser.add_argument("--output")

    args = parser.parse_args()

    if args.mode == "discover":
        data = asyncio.run(discover_product_urls(args.url, limit=args.limit))
        payload = {"site_url": args.url, "product_urls": data}
        _write_output(payload, args.output)
        return

    if args.mode == "extract":
        if not (settings.groq_api_key or os.getenv("GROQ_API_KEY")):
            raise SystemExit("GROQ_API_KEY environment variable not set")
        data = asyncio.run(extract_product(args.url, args.model, asset_id=args.asset_id))
        _write_output(data, args.output)
        return


if __name__ == "__main__":
    main()
