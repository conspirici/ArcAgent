"""
calendar_service.py
Module 5 (FR-5.1/5.2) — thin Calendar API adapter, mirroring the structure of
clickup_service.py (one integration per file). Reuses module2_service's Gmail
credential-rebuild helper (same Google Cloud project/OAuth grant as Gmail;
Design decision #2 in docs/module5_dev_plan.md) instead of a second login flow.

Design decision #7: on any Calendar API failure, log and return an empty
list rather than raising — the caller treats "no events" the same as "call
failed", satisfying "skip Module 5 for the run" without a separate exception
path threaded through every call site.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger(__name__)


def _calendar_service(account: dict) -> Any:
    from googleapiclient.discovery import build
    from backend.app.modules.email.service import _build_google_credentials

    creds = _build_google_credentials(account["id"])
    return build("calendar", "v3", credentials=creds, cache_discovery=False)


def parse_event_datetime(value: str | None) -> datetime | None:
    """Parses a Calendar API start/end value, which is either an RFC3339
    dateTime (timed event) or a bare YYYY-MM-DD date (all-day event)."""
    if not value:
        return None
    try:
        if len(value) == 10:
            return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except Exception:
        return None


def _normalize_event(event: dict) -> dict:
    start = (event.get("start") or {}).get("dateTime") or (event.get("start") or {}).get("date")
    end = (event.get("end") or {}).get("dateTime") or (event.get("end") or {}).get("date")
    attendees = [a.get("email") for a in event.get("attendees") or [] if a.get("email")]
    organizer_email = (event.get("organizer") or {}).get("email")
    return {
        "event_id": event.get("id"),
        "summary": event.get("summary"),
        "start": start,
        "end": end,
        "attendees": attendees,
        "organizer_email": organizer_email,
    }


def _list_events(account: dict, time_min: str, time_max: str) -> list[dict]:
    try:
        service = _calendar_service(account)
        response = service.events().list(
            calendarId="primary",
            timeMin=time_min,
            timeMax=time_max,
            singleEvents=True,
            orderBy="startTime",
        ).execute()
        return [_normalize_event(e) for e in response.get("items", [])]
    except Exception as exc:
        logger.error("Calendar API call failed for account %s: %s", account.get("id"), exc)
        return []


def list_upcoming_events(account: dict, days_ahead: int = 7) -> list[dict]:
    """FR-5.1: 7-day-ahead pull, used by the daily orchestration prep task."""
    now = datetime.now(timezone.utc)
    return _list_events(
        account,
        now.isoformat(),
        (now + timedelta(days=days_ahead)).isoformat(),
    )


def list_events_starting_soon(account: dict, within_minutes: int = 30) -> list[dict]:
    """FR-5.2: short-interval check for meetings about to start."""
    now = datetime.now(timezone.utc)
    return _list_events(
        account,
        now.isoformat(),
        (now + timedelta(minutes=within_minutes)).isoformat(),
    )
