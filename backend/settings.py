from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator


BASE_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BASE_DIR / ".env")


class Settings(BaseModel):
    app_name: str = "ArcAgent"
    base_dir: Path = BASE_DIR
    database_url: str = "postgresql://arcagent:arcpassword@localhost:5432/arcagent"
    redis_url: str = "redis://localhost:6379/0"
    web_dir: Path = BASE_DIR / "web"
    frontend_dir: Path = BASE_DIR / "frontend"

    groq_api_key: str | None = None
    groq_api_key_2: str | None = None
    groq_text_model: str = "llama-3.3-70b-versatile"
    groq_vision_model: str = "meta-llama/llama-4-scout-17b-16e-instruct"
    groq_max_calls_per_minute: int = 30
    groq_max_calls_per_day: int = 500

    google_service_account_json: Path | None = None
    google_sheet_id: str | None = None
    super_admin_email: str | None = None

    firebase_service_account_json: Path | None = None
    firebase_project_id: str | None = None

    gmail_client_secret_json: Path | None = None
    gmail_token_json: Path | None = None
    module2_triage_model: str = "llama-3.3-70b-versatile"
    module2_internal_domains: list[str] = Field(default_factory=list)
    module2_lookback_hours: int = 48
    module2_auto_sync_enabled: bool = False
    module2_auto_sync_hour: int = 7

    next_public_api_base_url: str = "http://localhost:8000"
    log_level: str = "INFO"
    uvicorn_reload: bool = False
    monitor_day: int = 6
    monitor_hour: int = 8

    @field_validator(
        "groq_max_calls_per_minute",
        "groq_max_calls_per_day",
        "monitor_day",
        "monitor_hour",
        "module2_lookback_hours",
        "module2_auto_sync_hour",
        mode="before",
    )
    @classmethod
    def _parse_ints(cls, value: object) -> object:
        if value in (None, ""):
            return value
        if isinstance(value, bool):
            return int(value)
        return int(value)

    @field_validator("module2_auto_sync_enabled", mode="before")
    @classmethod
    def _parse_bool(cls, value: object) -> object:
        if isinstance(value, bool):
            return value
        if value in (None, ""):
            return False
        return str(value).strip().lower() in {"1", "true", "yes", "on"}

    @field_validator("module2_internal_domains", mode="before")
    @classmethod
    def _parse_domains(cls, value: object) -> object:
        if value in (None, ""):
            return []
        if isinstance(value, list):
            return [str(item).strip().lower() for item in value if str(item).strip()]
        return [item.strip().lower() for item in str(value).split(",") if item.strip()]

    @field_validator("monitor_day")
    @classmethod
    def _validate_monitor_day(cls, value: int) -> int:
        if not 0 <= value <= 6:
            raise ValueError("monitor_day must be between 0 (Monday) and 6 (Sunday)")
        return value

    @field_validator("monitor_hour")
    @classmethod
    def _validate_monitor_hour(cls, value: int) -> int:
        if not 0 <= value <= 23:
            raise ValueError("monitor_hour must be between 0 and 23")
        return value

    @field_validator("module2_auto_sync_hour")
    @classmethod
    def _validate_module2_auto_sync_hour(cls, value: int) -> int:
        if not 0 <= value <= 23:
            raise ValueError("module2_auto_sync_hour must be between 0 and 23")
        return value

    @field_validator("module2_lookback_hours")
    @classmethod
    def _validate_module2_lookback_hours(cls, value: int) -> int:
        if value < 1:
            raise ValueError("module2_lookback_hours must be at least 1")
        return value


def _env_path(name: str) -> Path | None:
    raw = os.getenv(name)
    if not raw:
        return None
    return Path(raw).expanduser()


def load_settings() -> Settings:
    payload = {
        "app_name": os.getenv("APP_NAME", "ArcAgent"),
        "base_dir": BASE_DIR,
        "database_url": os.getenv("DATABASE_URL", "postgresql://arcagent:arcpassword@localhost:5432/arcagent"),
        "redis_url": os.getenv("REDIS_URL", "redis://localhost:6379/0"),
        "web_dir": BASE_DIR / "web",
        "frontend_dir": BASE_DIR / "frontend",
        "groq_api_key": os.getenv("GROQ_API_KEY"),
        "groq_api_key_2": os.getenv("GROQ_API_KEY_2"),
        "groq_text_model": os.getenv("GROQ_TEXT_MODEL", "llama-3.3-70b-versatile"),
        "groq_vision_model": os.getenv("GROQ_VISION_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct"),
        "groq_max_calls_per_minute": os.getenv("GROQ_MAX_CALLS_PER_MINUTE", "30"),
        "groq_max_calls_per_day": os.getenv("GROQ_MAX_CALLS_PER_DAY", "500"),
        "google_service_account_json": _env_path("GOOGLE_SERVICE_ACCOUNT_JSON"),
        "google_sheet_id": os.getenv("GOOGLE_SHEET_ID"),
        "super_admin_email": os.getenv("SUPER_ADMIN_EMAIL"),
        "gmail_client_secret_json": _env_path("GMAIL_CLIENT_SECRET_JSON"),
        "gmail_token_json": _env_path("GMAIL_TOKEN_JSON"),
        "module2_triage_model": os.getenv("MODULE2_TRIAGE_MODEL", os.getenv("GROQ_TEXT_MODEL", "llama-3.3-70b-versatile")),
        "module2_internal_domains": os.getenv("MODULE2_INTERNAL_DOMAINS", ""),
        "module2_lookback_hours": os.getenv("MODULE2_LOOKBACK_HOURS", "48"),
        "module2_auto_sync_enabled": os.getenv("MODULE2_AUTO_SYNC_ENABLED", "0"),
        "module2_auto_sync_hour": os.getenv("MODULE2_AUTO_SYNC_HOUR", "7"),
        "next_public_api_base_url": os.getenv("NEXT_PUBLIC_API_BASE_URL", "http://localhost:8000"),
        "log_level": os.getenv("LOG_LEVEL", "INFO"),
        "uvicorn_reload": os.getenv("UVICORN_RELOAD", "0").lower() in {"1", "true", "yes", "on"},
        "monitor_day": os.getenv("MONITOR_DAY", "6"),
        "monitor_hour": os.getenv("MONITOR_HOUR", "8"),
    }
    return Settings.model_validate(payload)


settings = load_settings()
