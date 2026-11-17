"""Request bodies for the Competitor Intelligence API."""
from __future__ import annotations

from pydantic import BaseModel


class AssetCreate(BaseModel):
    name: str | None = None
    url: str
    active: bool = True
    monitor_enabled: bool = True
    scrape_now: bool = False


class AssetUpdate(BaseModel):
    name: str | None = None
    active: bool | None = None
    monitor_enabled: bool | None = None


class ExtractRequest(BaseModel):
    model: str | None = None
