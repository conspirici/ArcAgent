"""Dev entrypoint: `python main.py` runs the API on :8000.

The application lives in backend/app (see backend/app/main.py); production
runs `uvicorn backend.app.main:app`.
"""
from backend.app.core.settings import settings
from backend.app.main import app  # noqa: F401  (re-exported for `uvicorn main:app`)

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("backend.app.main:app", host="0.0.0.0", port=8000, reload=settings.uvicorn_reload, log_config=None)
