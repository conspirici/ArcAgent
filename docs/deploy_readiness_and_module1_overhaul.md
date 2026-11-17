# Deploy Readiness and Module 1 Overhaul (2026-09-25 to 2026-09-26)

This records the work done to get ArcAgent deployable, and to make Module 1 (competitor price and stock monitoring) accurate and able to detect changes. It covers what was found, what changed, how each change was checked, and what's still open.

**Status:** all of it is implemented and tested. 90 tests pass, and the stack was rebuilt and started locally. None of it is committed yet.

---

## 1. Deployment target

| Part | Where it runs |
|---|---|
| Frontend (`web/`) | Vercel |
| Backend (API, Celery worker, beat, Postgres, Redis) | Docker Compose on one Oracle Cloud Ampere A1 VM: 2 OCPU, 12 GB RAM, ARM64 |
| Edge | Cloudflare (DNS and proxy), then Caddy on the VM |

What this setup implies:
- The frontend and API are on different domains, so every request is cross-origin.
- Docker images must be built for `linux/arm64`.
- All containers together have to fit in 12 GB.
- Cloudflare drops proxied requests after about 100 seconds, so a long job can't run inside an HTTP request.

---

## 2. Phased plan

| Phase | Scope | Status |
|---|---|---|
| 0 | Security: secrets, sign-in, unauthenticated endpoints, exposed ports | **Done** |
| 1 | Config and cleanup: URLs, CORS, frontend API client, pinned dependencies | **Done** |
| 2 | Database: Alembic as the only schema owner, migrations that build a fresh database, one connection pool | **Done** |
| — | Module 1 accuracy and change detection (review steps 1–3) | **Done** |
| — | Module 1 reliability (review step 4): Groq rate limit, stuck-run lock | Open |
| 4 | Move scraping out of the API into a `worker-browser` Celery queue; move in-memory state to Redis | Open. Do before Phase 3. |
| 3 | Restructure the backend into `backend/app/modules/*` (router → service → repository); fix blocking DB calls inside `async` routes; use `INSERT … ON CONFLICT` upserts instead of `db._LOCK` | Open |
| 5 | Separate arm64 images (slim API, Playwright worker), `compose.prod.yml`, Caddyfile, backups to OCI Object Storage | Open |
| 6 | GitHub Actions: arm64 builds → GHCR → SSH deploy, plus an `alembic check` step | Open |

Phase 4 comes before Phase 3. Moving scraping out of the API fixes production problems (Cloudflare timeouts, API stalls during crawls, being limited to one API process). The restructure is mostly about code layout.

---

## 3. Phase 0: Security

| Finding | Fix |
|---|---|
| `config/firebase-service-account.json` (a private key) was committed in `33e83b2` and is on `origin/main` | Untracked it with `git rm --cached`. The owner accepts the history risk (private repo; all keys will be rotated for production). |
| `config/arcagent-500714-….json` was untracked but not gitignored | `.gitignore` now ignores `config/*` (except `config/README.md`) and `.env.*` (except `.env.example`) |
| Any Google account could sign in, since only the token was checked, not the user | Sign-in allowlist in `backend/auth.py` (`ALLOWED_EMAILS`, `ALLOWED_EMAIL_DOMAINS`). Rejects with 403, or close code 4403 on the WebSocket, and requires a verified email. **If both are empty, anyone can sign in** (for local dev); a warning is logged at startup. |
| `/api/email/oauth/start` had no auth, so anyone could connect their own Gmail to the app | Replaced by the authenticated `GET /api/email/oauth/url`, which returns the consent URL for the frontend to navigate to. The callback `/auth/google/callback` stays public but only accepts states that endpoint issued. Removed the dead duplicate `/api/email/oauth/login`. |
| `COPY . .` baked `config/` (all credentials) into the Docker image | `.dockerignore` excludes `config`, `.env*`, `web`, `docs`, `tests`, `archive` and legacy migrations. `config/` is mounted into the containers at runtime. |
| Postgres and Redis ports were published on `0.0.0.0`, and Docker's own firewall rules bypass the host firewall | Postgres and the API are bound to `127.0.0.1`. Redis isn't published at all. |

## 4. Phase 1: Config and cleanup

**Backend settings** (`backend/settings.py`, all documented in `.env.example`):
- `PUBLIC_API_URL` and `PUBLIC_WEB_URL`.
- `CORS_ORIGINS`, which defaults to `PUBLIC_WEB_URL`, plus `CORS_ORIGIN_REGEX` for Vercel preview deployments.
- `GOOGLE_OAUTH_REDIRECT_URI`, which defaults to `$PUBLIC_API_URL/auth/google/callback`.
- `DB_POOL_SIZE` and `DB_MAX_OVERFLOW`.
- `ALLOWED_EMAILS` and `ALLOWED_EMAIL_DOMAINS`.
- `MODULE1_MAX_PRODUCTS`.

**Cross-origin setup:**
- CORS is driven by settings, with `allow_credentials=False`, because auth is a Bearer token and never a cookie.
- `credentials: 'include'` was removed from all frontend requests.

**Frontend:**
- About 50 hard-coded `http://localhost:8000` URLs were removed. `web/app/apiConfig.js` resolves API paths against `NEXT_PUBLIC_API_BASE_URL` and derives the WebSocket URL from it. `fetchWithAuth('/api/...')` takes relative paths.
- Added `web/.env.example`.
- Removed `output: "standalone"`, which Vercel doesn't need.

**Dependencies:**
- `requirements.txt` is pinned to the versions verified in the Docker image.
- Test and lint tools moved to `requirements-dev.txt`.
- Six packages that nothing imports were dropped.
- Pinning showed up a real problem: local Python had FastAPI 0.131 and Docker had 0.141. On 0.131 the Module 1 router was attached before its routes were defined, so all 22 Module 1 routes were missing. `app.include_router(main_api_router)` now sits at the bottom of `main.py`, which works on both versions.

**Deleted:** the duplicate `web/lib/firebase.js` and `web/lib/useAuth.js`, the empty `web/app/api/stream`, and `backend/scratch_fix_draft.py`.

**Archived** (2026-09-26, owner decision "not going to be used"):
- `ai_engine/` moved to `archive/ai_engine/`.
- `backend/goal_listener.py` and `backend/generic_extractor.py` moved to `archive/backend/`.
- See `archive/README.md`. `README.md` and `docs/ARCHITECTURE.md` were updated to match.

## 5. Phase 2: Database

- **The migrations couldn't build a fresh database.** The second revision had been autogenerated against a database that `create_all` had already populated, so on a clean database it tried to drop constraints that didn't exist. The history was squashed into one baseline, `db/alembic/versions/b7d3f1a9c2e4_baseline.py`.
  - The baseline reuses the old head's revision ID, so existing databases are already "at head" and need no `alembic stamp`.
  - The old revisions and `add_module3_columns.py` are kept in `db/alembic/legacy_versions/`, for reference only.
  - Checked with a build on an empty database, a comparison against the models, a full downgrade and rebuild, and a comparison against the live dev database.
- `create_all` was removed from `init_db()`. Alembic is now the only thing that changes the schema.
- `docker-compose.yml` has a one-off `migrate` service that runs `alembic upgrade head` once Postgres is healthy. The API, worker and beat wait for it to succeed.
- **One engine per process:** `module2_store.py` had its own engine, so every process ran two connection pools. It now imports `SessionLocal` from `backend/db.py`. The pool uses `pool_pre_ping` and `pool_recycle`.
- `DATABASE_URL` in compose is built from `POSTGRES_USER`, `POSTGRES_PASSWORD` and `POSTGRES_DB`. It was previously hard-coded to `arcpassword`.
- Services restart with `restart: unless-stopped`.
- `db._LOCK` was **kept on purpose**. Every DB call currently runs on the event-loop thread, so the lock costs nothing today. Removing it safely needs `ON CONFLICT` upserts, which is Phase 3.

---

## 6. Module 1 review

The review covered the pipeline code, plus live runs inside the API container against public test stores:
- Allbirds (Shopify)
- scrapeme.live (WooCommerce)
- books.toscrape.com (no structured data)
- webscraper.io (rendered by JavaScript)

The SRS defines Module 1 as **"Monitor e-commerce listings for price/stock changes."**

### What was found

| # | Problem | Evidence |
|---|---|---|
| 1 | **No change detection.** `changed_count` was set to the extracted count, snapshots were written but never read, and nothing alerted. | Code |
| 2 | Removed products were never flagged. `delete_products_not_in` was never called. | Code |
| 3 | Discovery stopped at 200 URLs without saying so | Allbirds has 294 products; 200 were monitored |
| 4 | Pages that aren't products were saved as products. The page title stood in for a missing name, so every page "succeeded". | scrapeme: 200 `/property/…` pages; books: `styles.css` saved as a product |
| 5 | WooCommerce's `@graph` wrapper wasn't parsed, so every WooCommerce product went through the browser and the LLM | scrapeme products took 20–27 s each through the LLM |
| 6 | Currency was never recorded | All results had `currency: null` |
| 7 | Discounts were missed: no compare-at price from structured data, and only the first variant was checked | Code |
| 8 | LLM output wasn't checked | One property page was saved as "12 Minden Rise" when the URL was "12 James Street" |
| 9 | Groq limits: 8 concurrent calls against about 8,000 tokens per minute; `GROQ_MAX_CALLS_PER_MINUTE` unused; the daily cap was per store | Code (**still open**) |
| 10 | A crash during a run leaves the store stuck as "already running" | Code (**still open**) |
| 11 | Unverified entries were only cleared by the manual Retry button | Code |
| 12 | Scraping runs inside the API process | Code (Phase 4) |

Two more bugs turned up while fixing these:
- Every product read from structured data had its stock reset to "unknown". `_normalize_offers_field` read `availability`, but normalized offers use the key `availability_raw`.
- A browser render could come back with less content than the plain HTTP fetch. Seen live: overlay removal stripped a page's prices. A failed render also failed the URL even when the plain fetch had worked.

---

## 7. Module 1 fixes

### 7.1 Extraction accuracy (`backend/extractor.py`)

**The price gate**
- A result is saved as a Product only if `result_has_price()` is true. Anything else goes to Unverified with a reason.
- `NoProductDataError` covers three cases: "No price shown on page", "Not a product page", and "LLM-reported price not found on page".

**Before any LLM call**
- `_has_price_signal()` rejects pages with no amount that looks like money. No Groq tokens are spent on them.

**LLM checks**
- The prompt now asks for `is_product_page`, and results where it's false are rejected.
- `_verify_llm_offers()` drops any offer whose price isn't found written on the page. A compare-at price that can't be found is cleared.
- The prompt also asks for a currency code on each offer.

**Structured data (JSON-LD)**
- Unwraps `@graph` and follows `mainEntity`.
- Handles `ProductGroup`/`hasVariant`, with one offer per variant.
- Reads prices from `priceSpecification`, including `StrikethroughPrice`/`ListPrice` as the compare-at price.
- Unpacks an AggregateOffer that contains nested offers.

**Currency**
- `_normalize_currency()` returns an ISO 4217 code. It maps unambiguous symbols and leaves `$` and `¥` unknown rather than guessing.
- Shopify's currency comes from `/meta.json`, with `/cart.js` as a fallback.

**Price parsing**
- `_safe_float()` handles `£`/`€`, currency codes, and the European `1.299,00` format. It used to turn that into 1.299.

**Headline discount**
- The `has_discount`, `discount_percent`, `original_price` and `discounted_price` fields now report the deepest markdown across all offers. The headline `price` is still the default offer's price.

**Product identity**
- `extract_product()` always returns the discovered URL as `product_url`. It never uses a URL read from the page.
- `confidence_flag` is true only for Shopify catalog and structured-data results, not LLM results.

**Render fallback**
- If the render fails, or shows no price while the plain fetch did, the plain fetch's copy of the page is used.

**Shopify**
- Checkout add-ons (package protection, returns coverage, gift cards) are filtered out using the handle, product type and tags.

**Discovery**
- `discover_products()` returns `Discovery(urls, truncated, source)`.
- A split-out product sitemap (e.g. `wp-sitemap-posts-product-1.xml`) is preferred, and its URLs skip the URL-shape check. Category and tag sitemaps are excluded.
- Static assets (`.css`, `.js`, `.ico`, fonts, `/static/`, `/wp-content/`, …) are never counted as products.
- The cap is `MODULE1_MAX_PRODUCTS` (default 2000). Truncation is logged.

### 7.2 Change detection

**Schema:** migration `e059e903750c_module1_change_detection.py` adds:
- `products.currency` and `products.delisted_at`
- a `product_changes` table (`asset_id`, `product_id`, `run_id`, `change_type`, `summary`, `old_value`, `new_value`, `detected_at`, indexed on `(asset_id, detected_at)`)

**Rules** (`backend/product_changes.py`, pure functions):

| Type | Fires when |
|---|---|
| `price` | The headline price moves by more than half a cent |
| `stock` | Stock flips between "in stock" and "out of stock". Changes to or from "unknown" are ignored. |
| `discount` | A sale starts or ends, or its depth changes by 1 percentage point or more |
| `variants` | On products with several offers: price changes on non-default offers, stock flips per offer, offers added or removed. These are combined into one event, with details in `new_value`. |
| `new` | A product appears, except on the store's first (baseline) run |
| `delisted` / `relisted` | A complete run no longer finds a product / finds it again |

**Persistence** (`backend/db.py`):
- `upsert_product(..., run_id, record_new)` compares against the stored row, writes `ProductChange` rows, and returns `changes`.
- Older rows saved with a trailing slash are re-keyed instead of duplicated.
- `reconcile_missing_products()` delists products that a complete run didn't find, and silently deletes old rows with no price.
  - It refuses to delist when more than 5 products and more than 50% of priced products are missing. That usually means the crawl failed, not that the store emptied.
- `purge_priceless_product()`, `delete_unverified_for_url()`, `list_product_changes()` (filter by store, date or run) and `get_product_history()`.

**Run flow** (`main.run_extraction_for_asset`):
1. Discover product URLs.
2. Extract each one. URLs that fail the price gate go to Unverified, and any old priceless row for them is removed.
3. Upsert each product with change recording, and clear its Unverified entry.
4. Run the delisting check, unless discovery was truncated or empty.
5. Set `changed_count` to the number of changed products plus the number delisted.
6. Send one `PRODUCT_CHANGES` notification per run that found changes.
7. The WebSocket `run_finished` event includes `changed_count`.

The Unverified retry path uses the same gate.

**Where changes show up:**
- `GET /api/changes?asset_id=&limit=` and `GET /api/products/{id}/history`.
- The daily digest's "E-COMMERCE CHANGES (LAST 24H)" section (`digest_service._ecommerce_change_lines`). It replaces "N product(s) changed", where N used to be every product.
- The Intelligence page:
  - a **Changes** tab
  - prices shown in the right currency (`Intl.NumberFormat`) in place of the hard-coded "$"
  - an "up to X% off" hint and a "delisted" badge
  - stats that count only listed products
  - a quiet refresh when a run finishes
- The CSV export has a `currency` column.

### 7.3 Tests

| File | Covers |
|---|---|
| `tests/test_module1_extraction.py` (33 tests) | Structured-data parsing (including a **real WooCommerce fixture**, `tests/fixtures/module1/woocommerce_graph_product.html`, checked through `_validate_payload` too), `ProductGroup`, strikethrough prices, AggregateOffer and mainEntity, price parsing, currency, headline discount, price gate and price signal, LLM price checking, asset and sitemap filtering, Shopify add-on filtering |
| `tests/test_product_changes.py` (15 tests) | Diff rules; persistence against the test database: baseline vs. new, trailing-slash re-keying, delist, purge and relist, refusing mass delisting, change-feed and history queries |
| `tests/test_auth_allowlist.py` (7 tests) | Allowlist logic, and how the URL and CORS settings derive their defaults |

Full suite: **90 passed**.

---

## 8. Checks against live sites

These ran in the API container (Linux, Playwright) against the throwaway `arcagent_test` database, using `run_extraction_for_asset`, the same function the UI and the weekly job call.

| Store | Before | After |
|---|---|---|
| Allbirds (Shopify) | 200 of 294, no currency | **293 of 293** real products (1 add-on dropped), USD, 16 s total |
| scrapeme.live (WooCommerce) | 200 property pages; real products via the LLM at about 25 s each | **20 real products from structured data**, GBP, "in stock", about 1 s each, no LLM calls (capped at 20 for the test) |
| books.toscrape.com | `.css`/`.ico` saved as "products" | 5 correct books via the LLM (£, in stock, low confidence); the listing page was rejected as "Not a product page" |
| webscraper.io | $1,281.99 | $1,281.99 USD (stock now "unknown": the page shows no stock information, and the LLM previously guessed "in stock") |

**Change detection, end to end.** After the Allbirds baseline run, the test altered two stored prices and one stock status, and inserted a product the store doesn't sell. The second run detected exactly:
- `Price USD 140.00 → USD 130.00 (-7.1%)`
- `Price USD 135.00 → USD 140.00 (+3.7%)`
- `Back in stock`
- `No longer listed (last seen at USD 99.00)`

It then sent the notification "www.allbirds.com: 2 price changes, 1 back in stock, 1 delisted".

---

## 9. What to expect on each store's first run after deploying

- Old rows without a price (pages that were never products) are removed quietly.
- Stores that were cut off at 200 products will log the newly found products as `new` changes once.
- Sales that were only on non-default variants may appear once as `Sale started`.
- Rows stored with a trailing slash are re-keyed, not duplicated.
- The migration `e059e903750c` runs automatically through the `migrate` service.

---

## 10. Still open

**Module 1 reliability (review step 4):**
- Enforce a global Groq rate limit (`GROQ_MAX_CALLS_PER_MINUTE`) and a global daily cap, and lower LLM concurrency. Without this, large stores with no structured data will still push products into Unverified on rate limits.
- Time out stale `running` Run rows, so a crash or deploy during a run doesn't lock a store forever.
- (Minor) `extract_product` reads `os.environ["GROQ_API_KEY"]` directly and ignores `GROQ_API_KEY_2` and `settings`.

**Phases 4 → 3 → 5 → 6** (see section 2).

**Before going public:**
- [ ] Rotate every credential in `config/` and `.env`. `config/firebase-service-account.json` is in git history.
- [ ] Set `ALLOWED_EMAILS` / `ALLOWED_EMAIL_DOMAINS`, `PUBLIC_API_URL`, `PUBLIC_WEB_URL`, and a strong `POSTGRES_PASSWORD` in the production `.env`.
- [ ] Vercel: Root Directory `web/`, `NEXT_PUBLIC_API_BASE_URL`, and an "Ignored Build Step" so backend-only commits don't rebuild the frontend.
- [ ] Firebase: add the Vercel domain to Authorized Domains.
- [ ] Google Cloud: add the production OAuth redirect URI.
- [ ] Oracle VM: 4 GB swap; ports 80 and 443 open only to Cloudflare's IP ranges (in both the security list and iptables); SSH with keys only.
- [ ] Cloudflare: SSL mode **Full (strict)**, with an Origin CA certificate on Caddy and `trusted_proxies` set.
- [ ] Nightly `pg_dump` to OCI Object Storage, and test a restore.
- [ ] Run the API as **one** uvicorn process until Phase 4, because Gmail login state and scrape progress are kept in memory.
- [ ] After the first deploy, hit `/api/health/browser` once to confirm Chromium launches on ARM64.

---

## 11. Files touched

**New**
- `backend/product_changes.py`
- `web/app/apiConfig.js`
- `web/.env.example`
- `config/README.md`
- `archive/README.md`
- `requirements-dev.txt`
- `db/alembic/versions/b7d3f1a9c2e4_baseline.py`
- `db/alembic/versions/e059e903750c_module1_change_detection.py`
- `tests/test_auth_allowlist.py`, `tests/test_module1_extraction.py`, `tests/test_product_changes.py`
- `tests/fixtures/module1/woocommerce_graph_product.html`
- this document

**Modified**
- Backend: `backend/auth.py`, `backend/settings.py`, `backend/db.py`, `backend/models.py`, `backend/module2_store.py`, `backend/module2_api.py`, `backend/extractor.py`, `backend/digest_service.py`, `main.py`
- Frontend: `web/app/components/AuthProvider.jsx`, `web/app/intelligence/page.jsx`, `web/app/triage/page.jsx`, `web/app/setup/page.jsx`, `web/app/pipeline/page.jsx`, `web/app/deliverables/page.jsx`, `web/app/meetings/page.jsx`, `web/app/components/NotificationCenter.jsx`, `web/next.config.js`
- Config and docs: `docker-compose.yml`, `.dockerignore`, `.gitignore`, `.env.example`, `requirements.txt`, `README.md`, `docs/ARCHITECTURE.md`

**Moved or removed**
- `ai_engine/`, `backend/goal_listener.py` and `backend/generic_extractor.py` moved to `archive/`.
- Old migrations and `backend/migrations/add_module3_columns.py` moved to `db/alembic/legacy_versions/`.
- Deleted `web/lib/*`, `web/app/api/stream/` and `backend/scratch_fix_draft.py`.
- `config/firebase-service-account.json` untracked (the file stays on disk).
