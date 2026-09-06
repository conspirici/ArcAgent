from __future__ import annotations

import asyncio
import json
import os
import re
import textwrap
from datetime import datetime
from typing import Any

from crawl4ai import AsyncWebCrawler, BrowserConfig, CacheMode, CrawlerRunConfig
from groq import Groq
from deep_translator import GoogleTranslator

from backend.db import count_usage, log_usage

DEFAULT_MODEL = os.getenv("GROQ_TEXT_MODEL", "llama-3.3-70b-versatile")
MAX_GROQ_PER_DAY = int(os.getenv("GROQ_MAX_CALLS_PER_DAY", "500"))


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _strip_noise(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript|template|svg|iframe)[^>]*>.*?</\1>", " ", html)
    html = re.sub(r"(?is)<header[^>]*>.*?</header>", " ", html)
    html = re.sub(r"(?is)<footer[^>]*>.*?</footer>", " ", html)
    html = re.sub(r"(?is)<nav[^>]*>.*?</nav>", " ", html)
    html = re.sub(r"(?is)<form[^>]*>.*?</form>", " ", html)
    html = re.sub(r"(?is)<aside[^>]*>.*?</aside>", " ", html)
    html = re.sub(r"(?is)<button[^>]*>.*?</button>", " ", html)
    html = re.sub(r"(?is)<[^>]+>", " ", html)
    html = re.sub(r"\s+", " ", html)
    return html.strip()


async def render_page(url: str, headers: dict | None = None, js_code: str | None = None) -> dict[str, str]:
    browser_cfg = BrowserConfig(
        headless=True,
        enable_stealth=True,
        java_script_enabled=True,
        verbose=False,
        headers=headers,
    )
    run_cfg = CrawlerRunConfig(
        cache_mode=CacheMode.BYPASS,
        wait_until="domcontentloaded",
        page_timeout=60000,
        delay_before_return_html=2.0,
        remove_overlay_elements=True,
        excluded_tags=["script", "style", "noscript", "template"],
        verbose=False,
        js_code=js_code,
    )
    async with AsyncWebCrawler(config=browser_cfg) as crawler:
        result = await crawler.arun(url, config=run_cfg)
    if not result.success:
        raise RuntimeError(result.error_message or "crawl4ai crawl failed")

    html = getattr(result, "html", None) or getattr(result, "cleaned_html", None) or ""
    text = getattr(result, "text", "") or _strip_noise(html)
    return {"text": _clean_text(text)}


def translate_text(text: str, chunk_size: int = 4000) -> str:
    if not text:
        return ""
    translator = GoogleTranslator(source='auto', target='en')
    chunks = [text[i:i + chunk_size] for i in range(0, len(text), chunk_size)]
    translated = []
    for chunk in chunks:
        try:
            translated.append(translator.translate(chunk))
        except Exception:
            translated.append(chunk)  # Fallback to original text on failure
    return " ".join(translated)


def _build_generic_prompt(text: str, user_prompt: str) -> str:
    preview_text = text[:12000]
    return textwrap.dedent(
        f"""
        You are a generic data extraction engine.

        Use ONLY the evidence in the provided text. Do not hallucinate.
        Return JSON only, no markdown, no explanation.
        
        The user wants to extract the following information:
        "{user_prompt}"
        
        Structure your JSON output as a dictionary of extracted key-value pairs or a list of objects depending on what the user asked for. Use logical, snake_case keys.

        Visible text (Translated to English):
        {preview_text}
        """
    ).strip()


def _extract_json_from_response(text: str) -> dict[str, Any] | list[Any]:
    text = (text or "").strip()
    if not text:
        return {}
    start_brace = text.find("{")
    start_bracket = text.find("[")
    
    if start_brace == -1 and start_bracket == -1:
        return {}
        
    if start_brace != -1 and (start_bracket == -1 or start_brace < start_bracket):
        start = start_brace
        end = text.rfind("}")
    else:
        start = start_bracket
        end = text.rfind("]")
        
    if start == -1 or end == -1 or end <= start:
        return {}
    try:
        return json.loads(text[start : end + 1])
    except Exception:
        return {}


async def extract_generic_data(url: str, prompt: str, asset_id: int | None = None, headers: dict | None = None, js_code: str | None = None) -> dict[str, Any]:
    page_data = await render_page(url, headers=headers, js_code=js_code)
    raw_text = page_data["text"]
    
    # Translate text before sending to LLM
    translated_text = await asyncio.to_thread(translate_text, raw_text)

    usage_today = count_usage("groq", since_iso=datetime.utcnow().strftime("%Y-%m-%d"), asset_id=asset_id)
    if usage_today >= MAX_GROQ_PER_DAY:
        raise RuntimeError("Groq daily quota cap reached for this project")

    llm_prompt = _build_generic_prompt(translated_text, prompt)
    client = Groq(api_key=os.environ["GROQ_API_KEY"])

    def _call_once() -> Any:
        log_usage("groq", DEFAULT_MODEL, asset_id=asset_id, product_url=url, kind="extract_generic")
        return client.chat.completions.create(
            model=DEFAULT_MODEL,
            messages=[
                {"role": "system", "content": "You output only valid JSON and nothing else."},
                {"role": "user", "content": llm_prompt},
            ],
            temperature=0.1,
            top_p=1,
            max_completion_tokens=2048,
            response_format={"type": "json_object"},
        )

    # Groq JSON mode requires the word JSON in the prompt and dict format, so we wrap in dict if user wanted list
    llm_prompt += "\nOutput your answer in a JSON object with a key 'results' that contains the data. If you absolutely cannot find the requested information in the text, return exactly {\"results\": null}."
    
    response = await asyncio.to_thread(_call_once)
    raw = response.choices[0].message.content or "{}"
    payload = _extract_json_from_response(raw)
    
    # Unwrap 'results' if it's there
    if isinstance(payload, dict) and "results" in payload:
        data = payload["results"]
    else:
        data = payload
        
    if not data or data == {}:
        return {
            "status": "NEEDS_INPUT",
            "message": "I can't find the requested information in this page. Do you want to stop the campaign or provide new instructions?",
            "extracted_data": {},
            "page_url": url,
        }
        
    return {
        "status": "SUCCESS",
        "extracted_data": data,
        "page_url": url,
    }
