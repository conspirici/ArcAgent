# Software Design Document (SDD)

## ARC Competitor Price Intelligence Agent — Module 1

### Version 1.0 | Sprint 1 | Status: APPROVED FOR DEVELOPMENT

-----

> **NOTE TO AI CODING AGENT (CODEX / CURSOR / CLAUDE CODE)**
> 
> This document is your single source of truth. Do not make assumptions.
> If you encounter a problem, a library conflict, or a missing detail — STOP,
> research the issue using web search, find the correct solution, and document
> what you found before writing code. Do not guess. Do not hallucinate library APIs.
> Every library version listed here is verified. Every code pattern is based on
> official documentation. Read this entire document before writing a single line.

-----

## Table of Contents

1. [Project Overview](#1-project-overview)
1. [Goals & Non-Goals](#2-goals--non-goals)
1. [System Architecture](#3-system-architecture)
1. [Technology Stack](#4-technology-stack)
1. [Project Structure](#5-project-structure)
1. [Module Breakdown](#6-module-breakdown)
1. [Data Schema](#7-data-schema)
1. [Phase 1: Product Discovery](#8-phase-1-product-discovery)
1. [Phase 2: Daily Monitoring](#9-phase-2-daily-monitoring)
1. [3-Tier Extraction System](#10-3-tier-extraction-system)
1. [Hallucination Prevention](#11-hallucination-prevention)
1. [Google Sheets Integration](#12-google-sheets-integration)
1. [Local CSV Backup](#13-local-csv-backup)
1. [Frontend (Test UI)](#14-frontend-test-ui)
1. [Configuration](#15-configuration)
1. [Environment Variables](#16-environment-variables)
1. [Error Handling & Logging](#17-error-handling--logging)
1. [Edge Cases & Solutions](#18-edge-cases--solutions)
1. [Installation & Run Instructions](#19-installation--run-instructions)
1. [Known Limitations](#20-known-limitations)

-----

## 1. Project Overview

**Client:** ARC Inc.
**Developer:** Mansoor
**Purpose:** Build an autonomous AI agent that monitors competitor product pricing,
stock availability, and promotions for Viviscal and Olaplex — outputting structured
daily data to Google Sheets and local CSV files.

**What this system does:**

- Discovers ALL publicly available products from target brand websites
- Extracts: product name, URL, price, stock status, discounts, variants, ratings
- Detects daily changes (price drops, restocks, new promotions)
- Generates a plain-English daily summary report using an LLM
- Writes structured data to separate Google Sheets per brand
- Saves local CSV backups to the project root
- Exposes a simple web UI to trigger runs and view logs manually

**What this system does NOT do (Sprint 1):**

- Real-time monitoring (daily is enough)
- Multi-user access or authentication
- Monitoring Amazon, Sephora, or any retailer (only DTC brand sites)
- Sending email/Slack notifications (Sprint 2)
- Dashboard visualization (Sprint 2)

-----

## 2. Goals & Non-Goals

### Goals

- Zero hardcoded CSS selectors — AI extracts data regardless of site structure
- Works on any tech stack: React, WordPress, Shopify, custom — does not matter
- 3-tier fallback so the system never silently fails
- Hallucination-safe: LLM only extracts from actual page content it was given
- Free to run locally: $0 cost beyond the VPS when deployed
- Deployable to a Linux VPS with no code changes — just environment variables

### Non-Goals

- Do not use paid scraping APIs (Firecrawl, Bright Data, Apify, Scrapingbee)
- Do not use OpenAI API (cost reasons)
- Do not build a React frontend (plain HTML/JS only for test UI)
- Do not implement authentication or multi-user sessions

-----

## 3. System Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                   FRONTEND TEST UI (FastAPI + HTML)             │
│   - "Run Discovery" button   - "Run Daily Monitor" button       │
│   - Live log stream          - Last run status per product      │
│   - Extraction tier used     - Confidence flags                 │
└──────────────────────────┬──────────────────────────────────────┘
                           │ HTTP (FastAPI routes)
┌──────────────────────────▼──────────────────────────────────────┐
│                     ORCHESTRATOR                                │
│                  orchestrator.py                                │
│   - Reads config/targets.json                                   │
│   - Decides PHASE 1 (Discovery) or PHASE 2 (Monitor)           │
│   - Manages per-product retry + tier escalation                 │
│   - Writes all logs to SQLite                                   │
│   - Triggers Google Sheets write + CSV save after each run      │
└────────┬──────────────────┬────────────────────────────────────┘
         │                  │
    PHASE 1             PHASE 2
    Discovery           Daily Monitor
    (on demand          (daily via APScheduler
    + weekly auto)       or manual trigger)
         │                  │
         └────────┬─────────┘
                  │
    ┌─────────────▼──────────────────────────────────┐
    │           3-TIER EXTRACTION ENGINE             │
    │                                                │
    │  TIER 1: crawl4ai                              │
    │  - Playwright headless browser                 │
    │  - JS rendering, popup removal, anti-bot       │
    │  - LLM extraction via Groq llama-3.3-70b       │
    │  - Pydantic validation + citation check        │
    │                │                               │
    │         [FAIL or null fields]                  │
    │                ▼                               │
    │  TIER 2: browser-use                           │
    │  - Human-like browser interaction              │
    │  - Click, scroll, dismiss, wait               │
    │  - DOM + visual extraction                     │
    │  - Same Pydantic validation                    │
    │                │                               │
    │         [FAIL or null fields]                  │
    │                ▼                               │
    │  TIER 3: Playwright screenshot + Groq Vision   │
    │  - Full-page screenshot (PNG)                  │
    │  - Send to llama-4-scout-17b-16e-instruct      │
    │  - Extract visible data from image             │
    │  - confidence_flag = True always               │
    │                │                               │
    │         [FAIL]                                 │
    │                ▼                               │
    │  MARK: EXTRACTION_FAILED                       │
    │  - Log reason + timestamp                      │
    │  - Write to sheet with status column           │
    └─────────────────────────────────────────────────┘
                  │
    ┌─────────────▼──────────────────────────────────┐
    │           DATA LAYER                           │
    │   SQLite: products.db                          │
    │   - products table (all discovered products)   │
    │   - snapshots table (daily price history)      │
    │   - run_logs table (execution history)         │
    └─────────────┬──────────────────────────────────┘
                  │
    ┌─────────────▼──────────────────────────────────┐
    │           OUTPUT LAYER                         │
    │   Google Sheets (gspread)                      │
    │   - "ARC Competitor Intelligence" workbook     │
    │   - Viviscal_Products tab                      │
    │   - Olaplex_Products tab                       │
    │   - Change_Log tab                             │
    │   - Run_Logs tab                               │
    │                                                │
    │   Local CSV (project root)                     │
    │   - viviscal_products.csv                      │
    │   - olaplex_products.csv                       │
    │   - change_log.csv                             │
    └────────────────────────────────────────────────┘
```

-----

## 4. Technology Stack

|Layer                           |Library      |Version  |License   |Install                                                |
|--------------------------------|-------------|---------|----------|-------------------------------------------------------|
|Crawling (Primary)              |crawl4ai     |>=0.8.6  |Apache 2.0|`pip install crawl4ai`                                 |
|Browser automation (fallback)   |browser-use  |>=0.1.40 |MIT       |`pip install browser-use`                              |
|Playwright (both tools use this)|playwright   |>=1.44.0 |Apache 2.0|`pip install playwright && playwright install chromium`|
|LLM provider                    |groq         |>=0.9.0  |MIT       |`pip install groq`                                     |
|Data validation                 |pydantic     |>=2.0.0  |MIT       |`pip install pydantic`                                 |
|Web framework                   |fastapi      |>=0.111.0|MIT       |`pip install fastapi`                                  |
|ASGI server                     |uvicorn      |>=0.30.0 |BSD       |`pip install uvicorn`                                  |
|Scheduler                       |apscheduler  |>=3.10.4 |MIT       |`pip install apscheduler`                              |
|Google Sheets                   |gspread      |>=6.0.0  |MIT       |`pip install gspread`                                  |
|Google Auth                     |google-auth  |>=2.29.0 |Apache 2.0|`pip install google-auth`                              |
|Database                        |sqlite3      |built-in |—         |built into Python                                      |
|HTTP client                     |httpx        |>=0.27.0 |BSD       |`pip install httpx`                                    |
|Environment vars                |python-dotenv|>=1.0.0  |BSD       |`pip install python-dotenv`                            |
|Async utilities                 |asyncio      |built-in |—         |built into Python                                      |

### LLM Models (all via Groq API — free tier)

|Purpose                    |Model ID                                   |Notes                         |
|---------------------------|-------------------------------------------|------------------------------|
|Text extraction + report   |`llama-3.3-70b-versatile`                  |Primary LLM for all text tasks|
|Vision / screenshot reading|`meta-llama/llama-4-scout-17b-16e-instruct`|Tier 3 fallback only          |
|Backup text model          |`meta-llama/llama-4-scout-17b-16e-instruct`|If 70b rate-limited           |

**IMPORTANT FOR CODING AGENT:** Groq API base URL is `https://api.groq.com/openai/v1`.
Use the `groq` Python SDK. Do not use litellm directly. Install with `pip install groq`.
The groq SDK is OpenAI-compatible so `groq.Groq()` has same interface as `openai.OpenAI()`.

**crawl4ai LLM config** uses LiteLLM internally. To use Groq inside crawl4ai’s
`LLMExtractionStrategy`, set provider to `"groq/llama-3.3-70b-versatile"` and
pass api_token from env. Verified from crawl4ai SDK reference docs.

-----

## 5. Project Structure

```
arc-intelligence-agent/
│
├── main.py                    # FastAPI app entry point
├── orchestrator.py            # Core run logic (Phase 1 + Phase 2)
├── scheduler.py               # APScheduler setup for daily + weekly runs
│
├── extraction/
│   ├── __init__.py
│   ├── tier1_crawl4ai.py      # Primary extraction via crawl4ai
│   ├── tier2_browser_use.py   # Fallback extraction via browser-use
│   ├── tier3_vision.py        # Screenshot + Groq vision fallback
│   └── validator.py           # Pydantic schema + citation validation
│
├── data/
│   ├── __init__.py
│   ├── database.py            # SQLite setup + all DB operations
│   └── models.py              # Pydantic models (ProductData, Snapshot, etc.)
│
├── outputs/
│   ├── __init__.py
│   ├── sheets.py              # Google Sheets writer (gspread)
│   └── csv_writer.py          # Local CSV writer
│
├── config/
│   └── targets.json           # Target brands, URLs, patterns
│
├── frontend/
│   └── index.html             # Single-file test UI
│
├── logs/                      # Auto-created at runtime
│   └── agent.log
│
├── screenshots/               # Auto-created at runtime (Tier 3)
│
├── viviscal_products.csv      # AUTO-GENERATED in project root
├── olaplex_products.csv       # AUTO-GENERATED in project root
├── change_log.csv             # AUTO-GENERATED in project root
│
├── products.db                # SQLite database (auto-created)
├── .env                       # Environment variables (never commit)
├── .env.example               # Template for env vars
├── requirements.txt           # All dependencies
└── README.md                  # Setup instructions
```

-----

## 6. Module Breakdown

### 6.1 main.py — FastAPI Entry Point

Responsibilities:

- Mount frontend HTML at route `/`
- Expose API routes:
  - `POST /api/run/discovery` — trigger Phase 1 for a brand
  - `POST /api/run/monitor` — trigger Phase 2 for all brands
  - `GET /api/status` — return last run status from SQLite
  - `GET /api/logs` — return last 100 log lines
  - `GET /api/products/{brand}` — return all products for a brand from SQLite
- Start APScheduler on app startup
- Serve `frontend/index.html` as static file at root

### 6.2 orchestrator.py — Core Logic

Responsibilities:

- Load `config/targets.json`
- For Phase 1: call URL discovery → for each URL call extraction engine → save to DB → write to sheets + CSV
- For Phase 2: load known URLs from DB → re-extract → compare with yesterday → detect changes → generate report → update sheets + CSV
- Handle per-product retry (max 2 retries before escalating tier)
- Log all actions with timestamps to SQLite `run_logs` table

### 6.3 extraction/tier1_crawl4ai.py

Responsibilities:

- Given a URL, use `AsyncWebCrawler` with `BrowserConfig(headless=True, stealth_mode=True)`
- Use `CrawlerRunConfig` with:
  - `wait_for="css:.price, css:[class*='price'], css:[class*='cost']"` with 5s timeout
  - `js_code` to scroll page and trigger lazy loads
  - `cache_mode=CacheMode.BYPASS` (always fresh data)
  - `LLMExtractionStrategy` with Groq llama-3.3-70b-versatile
  - `ProductData` Pydantic schema
  - Clear instruction string (see Section 11)
- Return: `ProductData` object or `None`
- On exception or empty result: return `None` (caller escalates to Tier 2)

### 6.4 extraction/tier2_browser_use.py

Responsibilities:

- Given a URL, create a `browser_use.Agent` with:
  - Task: plain-English instruction to find and return product data
  - LLM: Groq via LangChain ChatGroq (browser-use requires LangChain LLM)
  - `max_steps=15` to prevent infinite loops
- Parse agent output into `ProductData` via Pydantic
- Return: `ProductData` object or `None`

**NOTE FOR CODING AGENT:** browser-use requires a LangChain-compatible LLM.
Use `langchain_groq.ChatGroq` with model `"llama-3.3-70b-versatile"`.
Install: `pip install langchain-groq browser-use`.
Do not use the groq SDK directly here — use the LangChain wrapper.

### 6.5 extraction/tier3_vision.py

Responsibilities:

- Use `playwright` directly (not crawl4ai) to take a full-page screenshot
- Save screenshot to `screenshots/{brand}_{timestamp}.png`
- Read screenshot as base64
- Send to Groq vision API: model `meta-llama/llama-4-scout-17b-16e-instruct`
- Parse response into `ProductData` with `confidence_flag=True`
- Return: `ProductData` object or `None`

**NOTE FOR CODING AGENT:** Groq vision works via the standard chat completions endpoint
with `{"type": "image_url", "image_url": {"url": "data:image/png;base64,..."}}`.
Use the `groq` SDK: `client.chat.completions.create(model="meta-llama/llama-4-scout-17b-16e-instruct", messages=[...])`.
Always set `confidence_flag=True` for Tier 3 outputs.

### 6.6 extraction/validator.py

Responsibilities:

- Accept raw LLM JSON output string
- Parse with `ProductData.model_validate_json()`
- Run citation check: verify `cited_text` field actually appears (substring) in provided page markdown
- Run price sanity check: price must be > 0 and < 10000 (configurable)
- If validation fails: return `None` with logged reason
- If passes: return validated `ProductData`

### 6.7 data/database.py

Responsibilities:

- Create SQLite DB on first run with 3 tables: `products`, `snapshots`, `run_logs`
- `upsert_product()` — insert or update product record
- `get_all_products(brand)` — return all products for a brand
- `save_snapshot(product_id, date, price, in_stock, has_discount)` — daily record
- `get_yesterday_snapshot(product_id)` — for change detection
- `log_run(phase, brand, status, details)` — append to run_logs
- `get_recent_logs(limit=100)` — for frontend display

### 6.8 outputs/sheets.py

Responsibilities:

- Auth via Google Service Account JSON (path from env var)
- Open or create workbook “ARC Competitor Intelligence”
- Create tabs if not exist: `Viviscal_Products`, `Olaplex_Products`, `Change_Log`, `Run_Logs`
- `write_products(brand, products_list)` — overwrite entire brand sheet with current data
- `append_change(change_record)` — append row to Change_Log tab
- `append_run_log(log_record)` — append row to Run_Logs tab
- Color-code changed cells: price drop = light red, restock = light green, new discount = light yellow

### 6.9 outputs/csv_writer.py

Responsibilities:

- `write_products_csv(brand, products_list)` — write/overwrite `{brand}_products.csv` in project root
- `write_change_log_csv(change_record)` — append to `change_log.csv` in project root
- Always write headers if file does not exist

-----

## 7. Data Schema

### 7.1 ProductData (Pydantic Model)

```python
from pydantic import BaseModel, HttpUrl, Field, field_validator
from typing import Optional
from datetime import datetime

class ProductData(BaseModel):
    # Core identity
    product_name: str = Field(..., description="Full product name as shown on page")
    product_url: str = Field(..., description="Exact URL of the product page")
    brand: str = Field(..., description="Brand name: viviscal or olaplex")

    # Pricing
    price: Optional[float] = Field(None, description="Current selling price in USD")
    currency: str = Field(default="USD")
    original_price: Optional[float] = Field(None, description="Original price if discounted")
    discount_price: Optional[float] = Field(None, description="Sale price if discounted")
    discount_percent: Optional[float] = Field(None, description="Discount as percentage e.g. 20.0")
    has_discount: bool = Field(default=False)

    # Availability
    in_stock: Optional[bool] = Field(None, description="True if in stock, False if out of stock")

    # Additional info
    variants: Optional[list[str]] = Field(None, description="List of variant names e.g. sizes, flavors")
    rating: Optional[float] = Field(None, description="Product rating if visible e.g. 4.5")
    review_count: Optional[int] = Field(None, description="Number of reviews if visible")

    # Extraction metadata
    extraction_tier: int = Field(..., description="1=crawl4ai, 2=browser-use, 3=vision")
    confidence_flag: bool = Field(default=False, description="True if extraction uncertain")
    cited_text: Optional[str] = Field(None, description="Exact text LLM based extraction on")
    extraction_status: str = Field(default="SUCCESS", description="SUCCESS or EXTRACTION_FAILED")
    failure_reason: Optional[str] = Field(None, description="Why extraction failed if it did")

    # Timestamps
    last_checked: datetime = Field(default_factory=datetime.utcnow)

    @field_validator('price', 'original_price', 'discount_price')
    @classmethod
    def validate_price(cls, v):
        if v is not None:
            if v < 0 or v > 10000:
                raise ValueError(f"Price {v} out of valid range (0-10000)")
        return v

    @field_validator('discount_percent')
    @classmethod
    def validate_discount(cls, v):
        if v is not None:
            if v < 0 or v > 100:
                raise ValueError(f"Discount {v}% out of valid range")
        return v
```

### 7.2 ChangeRecord

```python
class ChangeRecord(BaseModel):
    brand: str
    product_name: str
    product_url: str
    change_type: str           # PRICE_CHANGE, STOCK_CHANGE, DISCOUNT_ADDED, DISCOUNT_REMOVED
    old_value: str
    new_value: str
    detected_at: datetime = Field(default_factory=datetime.utcnow)
```

### 7.3 SQLite Tables

```sql
-- Products table: one row per product, updated each run
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    brand TEXT NOT NULL,
    product_name TEXT NOT NULL,
    product_url TEXT UNIQUE NOT NULL,
    price REAL,
    currency TEXT DEFAULT 'USD',
    original_price REAL,
    discount_price REAL,
    discount_percent REAL,
    has_discount INTEGER DEFAULT 0,
    in_stock INTEGER,
    variants TEXT,         -- JSON string
    rating REAL,
    review_count INTEGER,
    extraction_tier INTEGER,
    confidence_flag INTEGER DEFAULT 0,
    extraction_status TEXT DEFAULT 'SUCCESS',
    failure_reason TEXT,
    last_checked TIMESTAMP,
    first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Snapshots: one row per product per day (history)
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER REFERENCES products(id),
    snapshot_date DATE NOT NULL,
    price REAL,
    in_stock INTEGER,
    has_discount INTEGER,
    discount_percent REAL,
    UNIQUE(product_id, snapshot_date)
);

-- Run logs: one row per execution
CREATE TABLE IF NOT EXISTS run_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    phase TEXT,            -- DISCOVERY or MONITOR
    brand TEXT,
    status TEXT,           -- SUCCESS, PARTIAL, FAILED
    products_found INTEGER,
    products_failed INTEGER,
    changes_detected INTEGER,
    details TEXT           -- JSON string with extra info
);
```

-----

## 8. Phase 1: Product Discovery

### When it runs

- Manually triggered from frontend
- Automatically every Sunday at 2:00 AM (weekly, via APScheduler)

### Step-by-step logic

```
PHASE 1 ALGORITHM for each brand in config:

1. LOG start of discovery run

2. TRY SITEMAP SEEDING:
   from crawl4ai import AsyncUrlSeeder, SeedingConfig
   seeder = AsyncUrlSeeder()
   config = SeedingConfig(
       source="sitemap+cc",
       pattern="*/product*"   # catches /products/, /product/, /shop/product etc
   )
   urls = await seeder.urls(brand_base_url, config)
   Filter urls: keep only those containing product-like patterns
   (see Section 15 for URL patterns per brand)

3. IF sitemap returns < 3 URLs:
   FALLBACK to BFS Deep Crawl:
   from crawl4ai.deep_crawling import BFSDeepCrawlStrategy
   from crawl4ai.deep_crawling.filters import FilterChain, URLPatternFilter
   filter_chain = FilterChain([
       URLPatternFilter(patterns=["*product*", "*shop*", "*buy*", "*hair*"])
   ])
   strategy = BFSDeepCrawlStrategy(
       max_depth=3,
       filter_chain=filter_chain,
       max_pages=200,
       include_external=False
   )
   Run crawler starting from brand base URL

4. VERIFY COVERAGE:
   Also crawl the "shop all" or "collections" page
   Use LLM to count "how many products are listed on this page"
   If discovered_count < listed_count * 0.85:
       LOG warning: "Coverage may be incomplete: found X of Y"
       Try DFS strategy as additional crawl
       Merge URL lists (deduplicate)

5. FOR EACH DISCOVERED URL:
   Run 3-tier extraction (see Section 10)
   Save result to SQLite products table
   If SUCCESS: mark product active
   If EXTRACTION_FAILED: still save URL with failed status

6. WRITE ALL PRODUCTS to:
   - Google Sheets (Viviscal_Products or Olaplex_Products tab)
   - Local CSV (viviscal_products.csv or olaplex_products.csv in root)

7. LOG completion: X products found, Y extracted, Z failed
```

-----

## 9. Phase 2: Daily Monitoring

### When it runs

- Manually triggered from frontend
- Automatically every day at 08:00 AM local time (APScheduler)

### Step-by-step logic

```
PHASE 2 ALGORITHM:

1. LOG start of monitoring run

2. LOAD all products from SQLite where extraction_status != 'PERMANENTLY_FAILED'

3. FOR EACH PRODUCT:
   a. Re-run 3-tier extraction
   b. Get yesterday's snapshot from SQLite
   c. COMPARE fields:
      - price changed? (allow 0.01 floating point tolerance)
      - in_stock changed?
      - has_discount changed?
      - discount_percent changed by > 1%?
   d. FOR EACH CHANGE DETECTED:
      - Create ChangeRecord
      - Append to SQLite change history
      - Append to Change_Log sheet tab
      - Append to change_log.csv
   e. Save today's snapshot to SQLite snapshots table
   f. UPDATE product record in SQLite with new values

4. GENERATE DAILY REPORT:
   Collect all ChangeRecords from this run
   Call Groq llama-3.3-70b-versatile:
   System: "You are a market intelligence analyst. Write a concise daily report."
   User: "Here are today's changes for {brand}: {changes_json}
          Write a plain English bullet-point summary.
          Start with most significant changes.
          Format: '• [Product Name]: [what changed] (was X, now Y)'"
   Store report text in run_logs

5. UPDATE Google Sheets:
   - Overwrite Viviscal_Products and Olaplex_Products tabs with latest data
   - Append changes to Change_Log tab
   - Append run summary to Run_Logs tab

6. UPDATE Local CSVs:
   - Overwrite viviscal_products.csv and olaplex_products.csv
   - Append to change_log.csv

7. LOG completion: X products checked, Y changes detected
```

-----

## 10. 3-Tier Extraction System

This is the core intelligence of the system. Every product URL goes through this.

```
EXTRACTION ENGINE for a single product URL:

INPUT: url (str), brand (str), product_name (str, optional)
OUTPUT: ProductData or ProductData with extraction_status='EXTRACTION_FAILED'

TIER 1 — crawl4ai:
  try:
    crawler = AsyncWebCrawler(config=BrowserConfig(
        headless=True,
        stealth_mode=True,
        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    ))
    run_config = CrawlerRunConfig(
        cache_mode=CacheMode.BYPASS,
        wait_for="networkidle",      # wait for JS to finish loading
        page_timeout=30000,          # 30 second timeout
        js_code=SCROLL_JS,           # scroll to trigger lazy loads (see below)
        extraction_strategy=LLMExtractionStrategy(
            llm_config=LLMConfig(
                provider="groq/llama-3.3-70b-versatile",
                api_token=os.getenv("GROQ_API_KEY")
            ),
            schema=ProductData.model_json_schema(),
            instruction=EXTRACTION_PROMPT,    # see Section 11
            extraction_type="schema",
            apply_chunking=False
        ),
        excluded_tags=["nav", "footer", "header", "script", "style"],
        remove_overlay_elements=True,   # removes popups/cookie banners
    )
    result = await crawler.arun(url, config=run_config)

    if result.extracted_content:
        raw = json.loads(result.extracted_content)
        validated = validator.validate(raw, result.markdown.raw_markdown)
        if validated:
            validated.extraction_tier = 1
            return validated

  except Exception as e:
    log(f"Tier 1 failed for {url}: {e}")

  → ESCALATE TO TIER 2

TIER 2 — browser-use:
  try:
    from langchain_groq import ChatGroq
    from browser_use import Agent

    llm = ChatGroq(
        model="llama-3.3-70b-versatile",
        api_key=os.getenv("GROQ_API_KEY"),
        temperature=0
    )
    agent = Agent(
        task=BROWSER_USE_TASK.format(url=url),  # see Section 11
        llm=llm,
        max_steps=15
    )
    result = await agent.run()
    # Parse agent's final output into ProductData
    parsed = parse_agent_output(result, url, brand)
    validated = validator.validate(parsed.model_dump(), source_text=str(result))
    if validated:
        validated.extraction_tier = 2
        return validated

  except Exception as e:
    log(f"Tier 2 failed for {url}: {e}")

  → ESCALATE TO TIER 3

TIER 3 — Vision:
  try:
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(url, timeout=30000)
        await page.wait_for_load_state("networkidle")
        screenshot_path = f"screenshots/{brand}_{int(time.time())}.png"
        await page.screenshot(path=screenshot_path, full_page=True)
        await browser.close()

    with open(screenshot_path, "rb") as f:
        image_b64 = base64.b64encode(f.read()).decode()

    client = groq.Groq(api_key=os.getenv("GROQ_API_KEY"))
    response = client.chat.completions.create(
        model="meta-llama/llama-4-scout-17b-16e-instruct",
        messages=[{
            "role": "user",
            "content": [
                {"type": "text", "text": VISION_PROMPT},
                {"type": "image_url", "image_url": {
                    "url": f"data:image/png;base64,{image_b64}"
                }}
            ]
        }],
        max_tokens=1000
    )
    raw = json.loads(response.choices[0].message.content)
    validated = validator.validate(raw, source_text="VISION_EXTRACTION")
    if validated:
        validated.extraction_tier = 3
        validated.confidence_flag = True  # always flag vision extractions
        return validated

  except Exception as e:
    log(f"Tier 3 failed for {url}: {e}")

  → ALL TIERS FAILED:
  return ProductData(
      product_name=product_name or url,
      product_url=url,
      brand=brand,
      extraction_tier=0,
      extraction_status="EXTRACTION_FAILED",
      failure_reason="All 3 tiers failed",
      confidence_flag=True,
      last_checked=datetime.utcnow()
  )
```

### SCROLL_JS (paste as constant in tier1_crawl4ai.py)

```javascript
// Scroll to trigger lazy loading
window.scrollTo(0, document.body.scrollHeight / 2);
await new Promise(r => setTimeout(r, 1000));
window.scrollTo(0, document.body.scrollHeight);
await new Promise(r => setTimeout(r, 1000));
window.scrollTo(0, 0);
```

-----

## 11. Hallucination Prevention

### Extraction Prompt (EXTRACTION_PROMPT constant)

```
You are a product data extraction agent. You will be given the content of a product page.

RULES — YOU MUST FOLLOW THESE EXACTLY:
1. Extract ONLY data that is explicitly present in the text provided to you.
2. If a field is not clearly present, set it to null. DO NOT guess or estimate.
3. For price: extract the number only (no currency symbols). E.g. 28.00 not "$28".
4. For in_stock: true if page says "In Stock", "Add to Cart", "Buy Now". False if "Out of Stock", "Sold Out", "Unavailable".
5. For has_discount: true only if you see both an original price AND a sale/reduced price.
6. For cited_text: copy the EXACT sentence or phrase from the text that contains the price information.
7. Do not infer. Do not calculate. Do not assume.

Return a JSON object matching this exact schema. No extra fields. No markdown fences.
```

### Browser-Use Task Prompt (BROWSER_USE_TASK constant)

```
Go to this URL: {url}

Find and return the following information about the product on this page:
- Product name (exact name shown on page)
- Current price (number only, e.g. 28.00)
- Is it in stock? (true/false)
- Is there a discount? (true/false)
- Original price if discounted (number only)
- Sale price if discounted (number only)

Return your answer as a JSON object only. No explanation. No markdown.
If you cannot find a value, set it to null.
Do not make up values.
```

### Vision Prompt (VISION_PROMPT constant)

```
Look at this product page screenshot carefully.

Extract the following from what you can SEE on screen:
- Product name
- Price (number only, e.g. 28.00)
- Is it in stock? Look for "Add to Cart", "Out of Stock", "Sold Out" buttons/text
- Is there a discount? Look for a crossed-out price next to a sale price
- Original price if you see one crossed out
- Sale/current price

Return ONLY a JSON object. No explanation. No markdown fences.
If you cannot clearly see a value, set it to null. Do not guess.
```

### Citation Validation Logic (in validator.py)

```python
def validate(self, raw_data: dict, source_text: str) -> Optional[ProductData]:
    try:
        product = ProductData.model_validate(raw_data)
    except ValidationError as e:
        self.logger.warning(f"Pydantic validation failed: {e}")
        return None

    # Citation check: only for Tier 1 (has source markdown)
    if source_text and source_text != "VISION_EXTRACTION":
        if product.cited_text and len(product.cited_text) > 5:
            if product.cited_text not in source_text:
                # Cited text not found in page — possible hallucination
                self.logger.warning(f"Citation not found in source. Flagging.")
                product.confidence_flag = True
                # Still return it but flagged — don't discard, let human review

    # Price sanity check
    if product.price is not None:
        if product.price <= 0 or product.price > 10000:
            self.logger.warning(f"Price {product.price} failed sanity check")
            return None

    return product
```

-----

## 12. Google Sheets Integration

### Auth Setup

Use a Google Service Account (not OAuth). Steps for developer:

1. Go to Google Cloud Console → Create project → Enable Google Sheets API + Google Drive API
1. Create Service Account → Download JSON key file
1. Share the target Google Sheet with the service account email (Editor access)
1. Save JSON key path to `.env` as `GOOGLE_SERVICE_ACCOUNT_JSON`

### Sheet Structure

**Workbook name:** `ARC Competitor Intelligence`

**Tab: Viviscal_Products** (and Olaplex_Products — identical structure)

|Column|Field          |Notes                       |
|------|---------------|----------------------------|
|A     |Product Name   |                            |
|B     |Product URL    |Clickable link              |
|C     |Price (USD)    |Current price               |
|D     |In Stock       |TRUE/FALSE                  |
|E     |Has Discount   |TRUE/FALSE                  |
|F     |Original Price |Blank if no discount        |
|G     |Discount %     |Blank if no discount        |
|H     |Variants       |Comma-separated             |
|I     |Rating         |Blank if not found          |
|J     |Review Count   |Blank if not found          |
|K     |Last Checked   |ISO datetime                |
|L     |Extraction Tier|1, 2, or 3                  |
|M     |Confidence Flag|TRUE if uncertain           |
|N     |Status         |SUCCESS or EXTRACTION_FAILED|

**Tab: Change_Log**

|Column|Field       |
|------|------------|
|A     |Detected At |
|B     |Brand       |
|C     |Product Name|
|D     |Change Type |
|E     |Old Value   |
|F     |New Value   |
|G     |Product URL |

**Tab: Run_Logs**

|Column|Field           |
|------|----------------|
|A     |Run At          |
|B     |Phase           |
|C     |Brand           |
|D     |Status          |
|E     |Products Found  |
|F     |Products Failed |
|G     |Changes Detected|
|H     |Summary Report  |

### Color Coding in Sheets

Use gspread `format_cell_range()` with `CellFormat`:

- Price dropped: light red background `#FFD7D7`
- Back in stock: light green background `#D7FFD7`
- Discount added: light yellow background `#FFFFD7`
- EXTRACTION_FAILED row: light grey background `#F0F0F0`

-----

## 13. Local CSV Backup

After every run (both Phase 1 and Phase 2), write:

**viviscal_products.csv** (project root)
**olaplex_products.csv** (project root)

Columns: same as Google Sheet columns above, in same order.
Use Python `csv` module. Overwrite completely each run (not append).
Write headers if file doesn’t exist.

**change_log.csv** (project root)
Append-only. Same columns as Change_Log sheet tab.
Write header row only if file doesn’t exist (first run).

-----

## 14. Frontend (Test UI)

Single HTML file at `frontend/index.html`. Served by FastAPI at route `/`.

### Required UI Elements

```
┌────────────────────────────────────────────────┐
│  ARC Competitor Intelligence — Control Panel   │
├────────────────────────────────────────────────┤
│  [Run Discovery: Viviscal]  [Run Discovery: Olaplex]  │
│  [Run Daily Monitor: All Brands]                      │
│  Status: [Last run: 2026-05-27 08:00 — SUCCESS]      │
├────────────────────────────────────────────────┤
│  LIVE LOG OUTPUT                               │
│  (scrollable div, updates via polling)         │
│  > [08:00:01] Starting Phase 2 monitor...      │
│  > [08:00:03] Viviscal: crawling 24 products   │
│  > [08:00:45] Change detected: Viviscal...     │
├────────────────────────────────────────────────┤
│  PRODUCT STATUS TABLE                          │
│  Brand | Name | Price | Stock | Tier | Status  │
│  ...rows from /api/products/{brand}...         │
└────────────────────────────────────────────────┘
```

### Implementation Notes

- Use plain HTML, CSS (inline or `<style>` tag), and vanilla JavaScript
- No React, no build tools, no npm
- Buttons call FastAPI endpoints via `fetch()`
- Log output: poll `GET /api/logs` every 3 seconds, append to div
- Product table: call `GET /api/products/viviscal` and `GET /api/products/olaplex`
- Show run status with color: green=SUCCESS, yellow=PARTIAL, red=FAILED
- No authentication required
- Use a clean, minimal design — this is an internal tool

-----

## 15. Configuration

### config/targets.json

```json
{
  "brands": [
    {
      "name": "viviscal",
      "display_name": "Viviscal",
      "base_url": "https://www.viviscal.com",
      "product_url_patterns": ["*/product*", "*/shop*", "*/hair*"],
      "shop_all_url": "https://www.viviscal.com/shop-all",
      "currency": "USD",
      "active": true
    },
    {
      "name": "olaplex",
      "display_name": "Olaplex",
      "base_url": "https://olaplex.com",
      "product_url_patterns": ["*/products*", "*/shop*"],
      "shop_all_url": "https://olaplex.com/collections/all",
      "currency": "USD",
      "active": true
    }
  ],
  "settings": {
    "max_retries_per_tier": 2,
    "delay_between_requests_seconds": 2,
    "max_products_per_brand": 500,
    "coverage_warning_threshold": 0.85,
    "price_sanity_min": 0.01,
    "price_sanity_max": 10000.0,
    "discovery_schedule_cron": "0 2 * * 0",
    "monitor_schedule_cron": "0 8 * * *"
  }
}
```

-----

## 16. Environment Variables

### .env.example (commit this, not .env)

```
# Groq API Key (get free at console.groq.com)
GROQ_API_KEY=your_groq_api_key_here

# Google Sheets Service Account
# Path to the downloaded JSON key file
GOOGLE_SERVICE_ACCOUNT_JSON=./google_service_account.json

# Google Sheet name (must match exactly)
GOOGLE_SHEET_NAME=ARC Competitor Intelligence

# App settings
PORT=8000
LOG_LEVEL=INFO

# Optional: set to true to skip Google Sheets (local CSV only)
SHEETS_DISABLED=false
```

-----

## 17. Error Handling & Logging

### Logging Setup

Use Python `logging` module. Write to both:

- Console (for development)
- `logs/agent.log` file (rotating, max 10MB, keep 5 backups)

Log format: `[TIMESTAMP] [LEVEL] [MODULE] message`

### Error Categories

|Error                      |Handling                                               |
|---------------------------|-------------------------------------------------------|
|Network timeout            |Retry up to 2 times with 5s backoff, then escalate tier|
|Bot detection / 403        |Immediately escalate to next tier, log as “bot blocked”|
|Pydantic validation failure|Log field errors, return None, escalate tier           |
|Citation not found         |Set confidence_flag=True, still return data            |
|Google Sheets auth failure |Log error, skip sheets, still write CSV                |
|Groq API rate limit        |Wait 60 seconds, retry once                            |
|Groq API error             |Log, escalate to next tier                             |
|All 3 tiers fail           |Write EXTRACTION_FAILED product record                 |
|SQLite error               |Log critical, stop run, do not corrupt data            |
|Screenshot capture fails   |Log, return None from Tier 3                           |

### Never do these

- Do not silently swallow exceptions with bare `except: pass`
- Do not crash the entire run because one product failed
- Do not write partial/unvalidated data to sheets
- Do not retry more than 2 times per tier (causes rate limiting)

-----

## 18. Edge Cases & Solutions

|Edge Case                                 |Detection                      |Solution                                                      |
|------------------------------------------|-------------------------------|--------------------------------------------------------------|
|JS-rendered prices (React sites)          |Price missing in Tier 1        |`wait_for="networkidle"` + scroll JS in crawl4ai              |
|Cookie/GDPR popup blocking content        |Tier 1 returns garbled markdown|`remove_overlay_elements=True` in crawl4ai config             |
|“Out of Stock” shown as greyed button     |LLM misreads as True           |Prompt instructs: look for “Add to Cart” as in-stock signal   |
|Product has variants with different prices|Single price extracted         |Store price range as string in variants field                 |
|Price in different currency               |Wrong number extracted         |Brand config specifies expected currency, flag if different   |
|Product page redirects to home            |Crawl returns home page content|Detect: if extracted product_name doesn’t match URL path, flag|
|Site uses CloudFlare protection           |Crawl4ai blocked               |Tier 2 browser-use uses stealth Playwright which handles CF   |
|New products added to site                |Not in DB                      |Weekly Phase 1 re-discovery catches new products              |
|Product removed from site                 |URL returns 404                |Mark product as `status=DISCONTINUED` in DB, grey row in sheet|
|Discount ends overnight                   |Discount fields become null    |Change detection catches has_discount True→False              |
|Floating point price comparison           |28.00 vs 28.001                |Use `abs(old - new) > 0.05` for change detection              |
|Site down during monitor run              |All extractions fail           |Log all as FAILED, do not clear yesterday’s data in sheet     |
|Google Sheets quota exceeded              |gspread raises error           |Retry with 30s backoff, max 3 times, then CSV only            |
|Groq rate limit mid-run                   |429 error from API             |Wait 60s, retry once per product                              |

-----

## 19. Installation & Run Instructions

The README.md must include these exact steps:

```bash
# 1. Clone and enter project
git clone <repo>
cd arc-intelligence-agent

# 2. Create virtual environment
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Install Playwright browser
playwright install chromium

# 5. Run crawl4ai setup (required first time)
crawl4ai-setup

# 6. Copy and fill environment variables
cp .env.example .env
# Edit .env with your GROQ_API_KEY and GOOGLE_SERVICE_ACCOUNT_JSON path

# 7. Run the app
python main.py

# 8. Open browser
# http://localhost:8000
```

### requirements.txt content

```
crawl4ai>=0.8.6
browser-use>=0.1.40
playwright>=1.44.0
groq>=0.9.0
langchain-groq>=0.2.0
pydantic>=2.0.0
fastapi>=0.111.0
uvicorn>=0.30.0
apscheduler>=3.10.4
gspread>=6.0.0
google-auth>=2.29.0
httpx>=0.27.0
python-dotenv>=1.0.0
```

-----

## 20. Known Limitations

1. **Anti-bot detection on very large brands:** Sites like Sephora or Amazon have enterprise-grade bot detection. This system is designed for DTC brand sites (Viviscal, Olaplex) which are less protected. It will work for Sprint 1.
1. **Groq free tier rate limits:** Groq’s free tier has per-minute token limits. With 50+ products, the daily run may take 15-30 minutes due to rate limit waits. This is acceptable for daily monitoring. In production, a paid Groq tier removes this.
1. **Vision (Tier 3) accuracy:** Screenshot-based extraction is the least accurate tier. It should be rare (triggered only when both Tier 1 and 2 fail). Always marked with `confidence_flag=True`.
1. **Product count verification is approximate:** The system estimates coverage by comparing found URLs vs. visible product count on the “shop all” page. It is not pixel-perfect but catches major gaps.
1. **No multi-currency support in Sprint 1:** All prices assumed USD. If a brand shows prices in multiple currencies, only the first/default currency is extracted.
1. **New products between weekly runs:** Products added between Sunday re-discovery runs won’t appear until the next Sunday. This is acceptable per client agreement.

-----

## Appendix A: Research Notes (For Coding Agent Reference)

**crawl4ai verified API patterns:**

- `AsyncWebCrawler` is the main class. Always use as async context manager.
- `BrowserConfig` controls the browser. `CrawlerRunConfig` controls per-run behavior.
- `LLMExtractionStrategy` is inside `crawl4ai.extraction_strategy` module.
- `LLMConfig` is inside `crawl4ai` module directly.
- `AsyncUrlSeeder` and `SeedingConfig` are in `crawl4ai` module.
- `BFSDeepCrawlStrategy` is in `crawl4ai.deep_crawling` module.
- `URLPatternFilter`, `FilterChain` are in `crawl4ai.deep_crawling.filters` module.
- Always run `crawl4ai-setup` after install to download browser binaries.

**browser-use verified API patterns:**

- `Agent` is the main class. Import from `browser_use`.
- Requires a LangChain-compatible LLM. Use `langchain_groq.ChatGroq`.
- `agent.run()` is async. Returns final result as string/structured output.
- `max_steps` prevents infinite loops. Default is too high for production.

**Groq SDK verified patterns:**

- `groq.Groq(api_key=...)` creates client.
- `client.chat.completions.create(model=..., messages=[...])` is the main call.
- Vision: pass image as `{"type": "image_url", "image_url": {"url": "data:image/png;base64,..."}}` in message content array.
- Rate limits on free tier: check `x-ratelimit-remaining-requests` header if needed.

**gspread verified patterns:**

- Auth: `gspread.service_account(filename=json_path)`
- Open sheet: `client.open(sheet_name)` or `client.open_by_key(sheet_id)`
- Get/create worksheet: `spreadsheet.worksheet(tab_name)` or `spreadsheet.add_worksheet(title, rows, cols)`
- Write: `worksheet.update([headers] + [rows])` — replaces all content
- Append: `worksheet.append_row(row_list)`
- Format: `gspread.utils.format_cell_range()` with `CellFormat` from `gspread_formatting`
- Install formatting: `pip install gspread-formatting`

-----

*End of SDD — Module 1*
*Document prepared by: Claude (Anthropic) for developer Mansoor / ARC Inc.*
*Approved architecture version: v1.0*
*Next document: Module 2 SDD (Multi-platform expansion + notifications)*