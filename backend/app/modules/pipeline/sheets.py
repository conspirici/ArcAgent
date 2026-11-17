"""
google_sheets_service.py
Pushes the current state of Leads and Clients tables to a master Google Sheet.

Uses a Google Service Account (no OAuth flow required), so it works perfectly
as an unattended daily cron job. Overwrites data in-place — zero storage growth.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)

PIPELINE_HEADERS = [
    "ID", "Company Name", "Contact Name", "Email",
    "Pipeline Stage", "Source", "Owner",
    "Days in Stage", "Date Entered Stage", "Created At"
]

CLIENT_HEADERS = [
    "ID", "Company Name", "Contact Name", "Email",
    "Current Step", "Tier", "Tier Score", "Status",
    "Days in Step", "Date Entered Step", "Created At",
    "Latest Deliverable"
]


def _days_since(dt: datetime | None) -> int | str:
    if not dt:
        return "N/A"
    now = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (now - dt).days


def _build_leads_rows(db_session) -> list[list[Any]]:
    from backend.app.core.models import Lead
    leads = db_session.query(Lead).order_by(Lead.id).all()
    rows = []
    for l in leads:
        rows.append([
            f"L-{l.id}",
            l.company_name or "",
            l.contact_name or "",
            l.email,
            l.pipeline_stage,
            l.source or "",
            l.owner or "",
            _days_since(l.date_entered_status),
            l.date_entered_status.isoformat() if l.date_entered_status else "",
            l.created_at.isoformat() if l.created_at else "",
        ])
    return rows


def _latest_deliverable_links(db_session) -> dict[int, str]:
    """Module 6 (FR-6.3): most recent generated Deliverable.drive_link per
    client, one query up front to avoid an N+1 per row."""
    from backend.app.core.models import Deliverable
    rows = (
        db_session.query(Deliverable)
        .filter(Deliverable.generated_at.isnot(None))
        .order_by(Deliverable.generated_at.desc())
        .all()
    )
    links: dict[int, str] = {}
    for d in rows:
        if d.client_id not in links:
            links[d.client_id] = d.drive_link or ""
    return links


def _build_clients_rows(db_session) -> list[list[Any]]:
    from backend.app.core.models import Client
    clients = db_session.query(Client).order_by(Client.id).all()
    deliverable_links = _latest_deliverable_links(db_session)
    rows = []
    for c in clients:
        rows.append([
            f"C-{c.id}",
            c.company_name or "",
            c.contact_name or "",
            c.email,
            c.current_step,
            c.tier or "",
            c.tier_score or "",
            c.status or "Active",
            _days_since(c.date_entered_status),
            c.date_entered_status.isoformat() if c.date_entered_status else "",
            c.created_at.isoformat() if c.created_at else "",
            deliverable_links.get(c.id, ""),
        ])
    return rows


def _get_service():
    """Build and return an authorised Google Sheets API service client."""
    try:
        from google.oauth2 import service_account
        from googleapiclient.discovery import build
    except ImportError:
        raise RuntimeError(
            "google-auth and google-api-python-client are required. "
            "Add them to requirements.txt."
        )

    from backend.app.core.settings import settings

    sa_path = settings.google_service_account_json
    if not sa_path or not sa_path.exists():
        raise RuntimeError(
            "GOOGLE_SERVICE_ACCOUNT_JSON not set or file not found. "
            "Place your service account key file and set the env var."
        )

    scopes = ["https://www.googleapis.com/auth/spreadsheets"]
    creds = service_account.Credentials.from_service_account_file(
        str(sa_path), scopes=scopes
    )
    return build("sheets", "v4", credentials=creds, cache_discovery=False)


def _overwrite_tab(service, sheet_id: str, tab_name: str, headers: list[str], rows: list[list]) -> None:
    """Clear a named tab and write headers + rows, creating the tab if absent."""
    sheets_api = service.spreadsheets()

    # Ensure the sheet (tab) exists — create it if not
    meta = sheets_api.get(spreadsheetId=sheet_id).execute()
    existing_titles = [s["properties"]["title"] for s in meta.get("sheets", [])]

    if tab_name not in existing_titles:
        body = {"requests": [{"addSheet": {"properties": {"title": tab_name}}}]}
        sheets_api.batchUpdate(spreadsheetId=sheet_id, body=body).execute()
        logger.info("Created sheet tab: %s", tab_name)

    # Clear the whole tab
    sheets_api.values().clear(
        spreadsheetId=sheet_id,
        range=f"{tab_name}!A:Z"
    ).execute()

    # Write header + data rows
    all_rows = [headers] + rows
    sheets_api.values().update(
        spreadsheetId=sheet_id,
        range=f"{tab_name}!A1",
        valueInputOption="RAW",
        body={"values": all_rows},
    ).execute()

    logger.info("Synced %d rows to sheet tab '%s'.", len(rows), tab_name)


def sync_crm_to_sheets(db_session=None) -> dict:
    """
    Main entry point called by the Celery daily orchestration task.
    Overwrites the Pipeline and Clients tabs in the master Google Sheet.
    Returns a summary dict with row counts.
    """
    from backend.app.core.settings import settings

    sheet_id = settings.google_sheet_id
    if not sheet_id:
        logger.warning("GOOGLE_SHEET_ID not set — skipping Google Sheets sync.")
        return {"skipped": True, "reason": "GOOGLE_SHEET_ID not configured"}

    close_session = db_session is None
    if close_session:
        from backend.app.core.database import get_session
        db_session = next(get_session())

    try:
        lead_rows = _build_leads_rows(db_session)
        client_rows = _build_clients_rows(db_session)

        service = _get_service()
        _overwrite_tab(service, sheet_id, "Pipeline", PIPELINE_HEADERS, lead_rows)
        _overwrite_tab(service, sheet_id, "Clients", CLIENT_HEADERS, client_rows)

        return {
            "skipped": False,
            "leads_synced": len(lead_rows),
            "clients_synced": len(client_rows),
        }
    except Exception as exc:
        logger.error("Google Sheets sync failed: %s", exc, exc_info=True)
        return {"skipped": False, "error": str(exc)}
    finally:
        if close_session:
            db_session.close()
