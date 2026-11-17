# syntax=docker/dockerfile:1.7
#
# Two images from one Dockerfile (both build natively for linux/arm64 and
# linux/amd64):
#
#   --target api      slim: FastAPI, the default Celery worker, beat and the
#                     Alembic migrate job. No browser.
#   --target browser  worker-browser: adds crawl4ai + Playwright Chromium and
#                     consumes only the Celery `browser` queue (scraping).
#
# Both run as an unprivileged user (uid/gid 10001). The mounted config/
# directory must be writable by that uid (the Gmail token is rewritten on
# refresh):  sudo chown -R 10001:10001 config

ARG PYTHON_VERSION=3.12

# ---------------------------------------------------------------- base
FROM python:${PYTHON_VERSION}-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --create-home --home-dir /home/app app
WORKDIR /app

# ---------------------------------------------------------------- deps
FROM base AS api-deps
COPY requirements-api.txt .
RUN pip install -r requirements-api.txt

FROM api-deps AS browser-deps
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
COPY requirements-browser.txt .
RUN pip install -r requirements-browser.txt \
 && playwright install --with-deps chromium \
 && rm -rf /var/lib/apt/lists/* \
 && chmod -R o+rx /ms-playwright

# ---------------------------------------------------------------- api
FROM api-deps AS api
COPY --chown=app:app backend ./backend
COPY --chown=app:app db ./db
COPY --chown=app:app main.py ./
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"
# Runtime state lives in Redis, so several worker processes are safe.
# --proxy-headers: real scheme/client IP from Caddy (X-Forwarded-*).
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--workers", "2", "--proxy-headers", "--forwarded-allow-ips", "*"]

# ---------------------------------------------------------------- browser
FROM browser-deps AS browser
COPY --chown=app:app backend ./backend
COPY --chown=app:app db ./db
COPY --chown=app:app main.py ./
USER app
# One scrape task at a time per process; each run already drives
# MAX_CONCURRENT_EXTRACTIONS products and MAX_CONCURRENT_RENDERS browsers.
CMD ["celery", "-A", "backend.app.core.celery_app", "worker", "-Q", "browser", \
     "--concurrency", "1", "--hostname", "browser@%h", "--loglevel", "info"]
