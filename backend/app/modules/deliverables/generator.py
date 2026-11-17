"""
deliverable_generator.py
Module 6 (FR-6.1-6.4) — TemplateStore + DocComposer + DriveWriter (SDD §3.4.1),
combined into one module at this scale (7 templates, one merge function, one
Drive call) rather than three separate files.

Templates are versioned files under backend/deliverable_templates/ — document
*content* isn't a business rule (unlike the thresholds table's day-counts),
so it's a code asset, not runtime config (docs/module6_dev_plan.md §2.2).

Auth reuses the Gmail/Calendar OAuth grant (module2_service._build_google_
credentials), not a bare service account — a service account has 0 bytes of
its own Drive storage and can't upload into a regular personal-Drive folder
without Google Workspace + Shared Drives (see _drive_service()).

Review-before-send workflow (generate -> optionally revise -> approve/send):
the working Doc a step's deliverable renders into is NEVER shared with the
client — request_deliverable_changes() can revise it freely with zero risk
of the client seeing an intermediate version, since they have no access to
it at all until approve_and_send_deliverable() exports a frozen PDF
snapshot and shares *that* instead. A PDF has no edit history to expose.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from string import Template
from typing import Any

from backend.app.core.logging_utils import get_logger
from backend.app.core.settings import settings
from backend.app.core.llm_rate_limit import acquire_groq_slot

logger = get_logger("arcagent.module6.deliverable_generator")

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

# FR-6.1: one template per client-process step (Steps 1-6 of CLIENT_STEPS —
# "Client Presentation" and "Finished/Paused" have no deliverable).
STEP_TEMPLATES: dict[str, tuple[str, str]] = {
    "Pre-Client Onboarding": ("onboarding_packet.html", "Onboarding Packet"),
    "Reimbursement Strategy & Payment": ("reimbursement_memo.html", "Reimbursement Memo"),
    "Infrastructure Setup": ("infrastructure_checklist.html", "Infrastructure Checklist"),
    "Placement": ("distributor_tracker.html", "Distributor Tracker"),
    "Marketing & Social Media Outreach": ("marketing_brief.html", "Marketing Brief"),
    "Expansion": ("expansion_roadmap.html", "Expansion Roadmap"),
}

# FR-6.4: sentinel `Deliverable.step` value for the weekly report — deliberately
# not a real CLIENT_STEPS value, and reuses the same table rather than a new one.
WEEKLY_STEP_LABEL = "Weekly Status Report"
WEEKLY_TEMPLATE: tuple[str, str] = ("weekly_status_report.html", "Weekly Status Report")
WEEKLY_REPEAT_WINDOW_DAYS = 6

WEEKLY_SUMMARY_SYSTEM_PROMPT = (
    "You are an account-management assistant. Summarize the recent email "
    "activity below in 1-2 plain sentences, suitable for a weekly status "
    "report. Output only the summary text, no preamble."
)


def _template_for_step(step: str) -> tuple[str, str] | None:
    if step == WEEKLY_STEP_LABEL:
        return WEEKLY_TEMPLATE
    return STEP_TEMPLATES.get(step)


def _days_since(dt: datetime | None) -> str:
    if not dt:
        return "—"
    now = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return str((now - dt).days)


def _client_merge_fields(client) -> dict[str, str]:
    date_entered = client.date_entered_status
    date_entered_str = "—"
    if date_entered:
        d = date_entered if date_entered.tzinfo else date_entered.replace(tzinfo=timezone.utc)
        date_entered_str = d.strftime("%Y-%m-%d")
    return {
        "company_name": client.company_name or client.contact_name or client.email or "—",
        "contact_name": client.contact_name or "—",
        "email": client.email or "—",
        "current_step": client.current_step or "—",
        "tier": str(client.tier) if client.tier is not None else "—",
        "tier_score": str(client.tier_score) if client.tier_score is not None else "—",
        "status": client.status or "—",
        "days_in_step": _days_since(date_entered),
        "date_entered_step": date_entered_str,
        "generated_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "recent_activity_summary": "",
    }


def _render_template(template_file: str, fields: dict[str, str]) -> str:
    text = (TEMPLATES_DIR / template_file).read_text(encoding="utf-8")
    return Template(text).safe_substitute(fields)


def _recent_activity_summary(client, db_session) -> str:
    """Fail-soft: [] emails -> a plain "no activity" line; Groq quota/failure
    -> "" (the weekly report still generates, just without this paragraph)."""
    from backend.app.core.models import EmailMessage

    recent = (
        db_session.query(EmailMessage)
        .filter(EmailMessage.sender_email == client.email)
        .order_by(EmailMessage.received_at.desc())
        .limit(5)
        .all()
    )
    if not recent:
        return "No recent email activity on file."

    from backend.app.modules.email.service import _groq_clients
    from backend.app.modules.email.repository import check_and_increment_daily_llm_usage

    if not check_and_increment_daily_llm_usage(limit=1000):
        logger.warning("Groq daily quota full. Skipping weekly-summary generation for %s", client.email)
        return ""

    thread_history = "\n\n".join(
        f"[{m.received_at}] {m.subject}: {(m.body_text or m.snippet or '')[:400]}"
        for m in reversed(recent)
    )
    for _, groq_client in _groq_clients():
        for attempt in range(2):
            try:
                acquire_groq_slot()
                completion = groq_client.chat.completions.create(
                    model="openai/gpt-oss-20b",
                    messages=[
                        {"role": "system", "content": WEEKLY_SUMMARY_SYSTEM_PROMPT},
                        {"role": "user", "content": thread_history},
                    ],
                    temperature=0.2,
                    max_completion_tokens=200,
                )
                content = (completion.choices[0].message.content or "").strip()
                if content:
                    return content
            except Exception as exc:
                logger.warning("Groq weekly-summary attempt %d failed: %s", attempt, exc)
    return ""


def _drive_service() -> Any:
    """Uses the same OAuth grant as Gmail/Calendar (module2_service's
    _build_google_credentials), not the service account this originally
    shipped with. A bare service account has 0 bytes of its own Drive
    storage — every upload into a regular (non-Shared-Drive) folder fails
    with storageQuotaExceeded regardless of how the folder is shared,
    because Google still bills the upload against the service account's own
    quota, not the folder owner's. Shared Drives sidestep that but require
    Google Workspace, which isn't available on a plain personal Gmail
    account. Reusing the human's own OAuth token means files are created
    under their real account and count against their normal 15GB quota."""
    try:
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise RuntimeError(
            "google-api-python-client is required. Add it to requirements.txt."
        ) from exc

    from backend.app.modules.email.repository import list_email_accounts
    from backend.app.modules.email.service import _build_google_credentials

    accounts = [a for a in list_email_accounts() if a.get("active")]
    if not accounts:
        raise RuntimeError(
            "No connected Gmail account found — connect one under Triage first. "
            "Deliverable generation reuses that OAuth grant for Drive access."
        )

    creds = _build_google_credentials(accounts[0]["id"])
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _find_or_create_client_folder(service, client) -> str:
    root = settings.google_drive_root_folder_id
    folder_name = f"{client.company_name or client.contact_name or client.email} (C-{client.id})"
    escaped_name = folder_name.replace("\\", "\\\\").replace("'", "\\'")
    query = (
        f"name = '{escaped_name}' and mimeType = 'application/vnd.google-apps.folder' "
        f"and '{root}' in parents and trashed = false"
    )
    response = service.files().list(q=query, fields="files(id, name)", spaces="drive").execute()
    files = response.get("files", [])
    if files:
        return files[0]["id"]

    body = {"name": folder_name, "mimeType": "application/vnd.google-apps.folder", "parents": [root]}
    created = service.files().create(body=body, fields="id").execute()
    logger.info("Module 6: created Drive folder '%s' for client %s", folder_name, client.id)
    return created["id"]


def _create_doc(service, folder_id: str, title: str, html: str) -> tuple[str, str]:
    from googleapiclient.http import MediaIoBaseUpload

    media = MediaIoBaseUpload(BytesIO(html.encode("utf-8")), mimetype="text/html", resumable=False)
    body = {"name": title, "mimeType": "application/vnd.google-apps.document", "parents": [folder_id]}
    created = service.files().create(body=body, media_body=media, fields="id, webViewLink").execute()
    return created["id"], created.get("webViewLink", "")


LINK_PLACEHOLDER = "[[DELIVERABLE_LINK]]"


def _draft_client_email(title_prefix: str, fields: dict[str, str]) -> tuple[str, str]:
    """Subject/body for the pending outbound email auto-drafted alongside a
    deliverable — held for human review, never sent automatically. The link
    is a placeholder: the real, client-facing link doesn't exist yet (it's a
    PDF snapshot only created at approval time), so it's substituted in by
    approve_and_send_deliverable() right before the message is sent."""
    subject = f"Your {title_prefix} — {fields['company_name']}"
    body = (
        f"Hi {fields['contact_name']},\n\n"
        f"Please find your {title_prefix.lower()} attached here: {LINK_PLACEHOLDER}\n\n"
        "Let us know if you have any questions.\n\n"
        "Best,\n"
        "Your account team"
    )
    return subject, body


def _complete_deliverable(deliverable, client, db_session) -> bool:
    """Renders + uploads the document for an already-inserted, pending
    Deliverable row. Never raises — on failure the row stays pending
    (generated_at IS NULL) for retry_pending() to pick up later (SDD §6:
    "On failure, leave deliverable generation pending and retry next run")."""
    template = _template_for_step(deliverable.step)
    if not template:
        logger.warning("Module 6: no template for step %r, skipping deliverable %s", deliverable.step, deliverable.id)
        return False

    template_file, title_prefix = template
    try:
        fields = _client_merge_fields(client)
        if deliverable.step == WEEKLY_STEP_LABEL:
            fields["recent_activity_summary"] = _recent_activity_summary(client, db_session)

        html = _render_template(template_file, fields)
        service = _drive_service()
        folder_id = _find_or_create_client_folder(service, client)
        doc_title = f"{title_prefix} — {fields['company_name']} — {fields['generated_date']}"
        doc_id, link = _create_doc(service, folder_id, doc_title, html)

        deliverable.generated_at = datetime.now(timezone.utc)
        deliverable.drive_link = link
        deliverable.drive_file_id = doc_id
        deliverable.content_html = html
        deliverable.last_error = None
        if deliverable.step != WEEKLY_STEP_LABEL:
            subject, body = _draft_client_email(title_prefix, fields)
            deliverable.email_subject = subject
            deliverable.email_body = body
        db_session.commit()
        logger.info("Module 6: generated '%s' for client %s (%s)", deliverable.step, client.id, link)
        try:
            from backend.app.modules.notifications.service import create_notification
            create_notification(
                title=f"Deliverable ready: {title_prefix}",
                message=f"{title_prefix} generated for {fields['company_name']}.",
                type="DELIVERABLE_READY",
                action_url="/deliverables",
            )
        except Exception as exc:
            logger.warning("Module 6: failed to raise deliverable-ready notification: %s", exc)
        return True
    except Exception as exc:
        logger.error(
            "Module 6: failed to generate deliverable %s for client %s: %s",
            deliverable.step, client.id, exc, exc_info=True,
        )
        db_session.rollback()
        # A fresh write after the rollback above — that rollback discards
        # any partial state from the failed attempt, so last_error has to
        # be set and committed separately or it would be wiped out too.
        deliverable.last_error = str(exc)[:500]
        db_session.commit()
        return False


def generate_for_step(client, step: str, db_session) -> Any | None:
    """FR-6.2: called from setup_api.py's update_step on every step
    transition. No-op for steps without a template (Client Presentation,
    Finished/Paused). Dedup: one row per (client_id, step) — see
    docs/module6_dev_plan.md Design decision #4."""
    if not settings.google_drive_root_folder_id:
        logger.warning("GOOGLE_DRIVE_ROOT_FOLDER_ID not set — skipping Module 6 deliverable generation.")
        return None
    if step not in STEP_TEMPLATES:
        return None

    from backend.app.core.models import Deliverable

    existing = (
        db_session.query(Deliverable)
        .filter(Deliverable.client_id == client.id, Deliverable.step == step)
        .first()
    )
    if existing and existing.generated_at:
        return existing
    if not existing:
        existing = Deliverable(client_id=client.id, step=step)
        db_session.add(existing)
        db_session.commit()
        db_session.refresh(existing)

    _complete_deliverable(existing, client, db_session)
    return existing


def retry_pending(db_session=None) -> dict:
    """Called from run_daily_orchestration (Design decision #6) — completes
    any Deliverable row still stuck at generated_at IS NULL from a prior
    Drive failure."""
    if not settings.google_drive_root_folder_id:
        return {"skipped": True, "reason": "GOOGLE_DRIVE_ROOT_FOLDER_ID not configured"}

    from backend.app.core.models import Deliverable, Client

    close_session = db_session is None
    if close_session:
        from backend.app.core.database import get_session
        db_session = next(get_session())
    try:
        pending = db_session.query(Deliverable).filter(Deliverable.generated_at.is_(None)).all()
        attempted = 0
        completed = 0
        for deliverable in pending:
            client = db_session.get(Client, deliverable.client_id)
            if not client:
                continue
            attempted += 1
            if _complete_deliverable(deliverable, client, db_session):
                completed += 1
        return {"skipped": False, "attempted": attempted, "completed": completed}
    finally:
        if close_session:
            db_session.close()


def retry_one(deliverable_id: int, db_session) -> dict:
    """On-demand retry for a single deliverable — the Deliverables page's
    Retry button. Same completion path as retry_pending(), scoped to one row
    instead of every pending one, so a person doesn't have to wait for the
    07:00 daily retry after fixing whatever caused a Drive failure."""
    from backend.app.core.models import Deliverable, Client

    deliverable = db_session.get(Deliverable, deliverable_id)
    if not deliverable:
        return {"error": "Deliverable not found"}
    client = db_session.get(Client, deliverable.client_id)
    if not client:
        return {"error": "Client not found"}

    ok = _complete_deliverable(deliverable, client, db_session)
    return {
        "status": "generated" if ok else "failed",
        "drive_link": deliverable.drive_link,
        "generated_at": deliverable.generated_at.isoformat() if deliverable.generated_at else None,
    }


CHANGES_SYSTEM_PROMPT = """You are editing an existing client-facing business document (HTML). \
You will be given the document's current HTML and a plain-language instruction describing what to \
change. Apply ONLY the requested change — do not rewrite unrelated sections, do not invent new facts \
about the client or the business, and preserve the existing HTML structure/tags/placeholders style. \
Output ONLY the complete revised HTML document, nothing else — no markdown fences, no commentary."""


def request_deliverable_changes(deliverable_id: int, instructions: str, db_session) -> dict:
    """FR-6.2 extension: revises an already-generated deliverable's working
    Doc in place, from a plain-language instruction, via Groq. Only touches
    the private working Doc (drive_file_id/content_html) — never the
    client-facing snapshot, so this can be called any number of times with
    zero risk of the client seeing an intermediate draft (see module
    docstring)."""
    from backend.app.core.models import Deliverable

    deliverable = db_session.get(Deliverable, deliverable_id)
    if not deliverable:
        return {"error": "Deliverable not found"}
    if not deliverable.content_html or not deliverable.drive_file_id:
        return {"error": "This deliverable hasn't been generated yet"}
    if deliverable.approved_at:
        return {"error": "This deliverable has already been sent to the client and can no longer be revised"}
    if not instructions or not instructions.strip():
        return {"error": "Describe what you'd like changed"}

    from backend.app.modules.email.service import _groq_clients

    user_message = f"Current HTML:\n{deliverable.content_html}\n\nRequested change:\n{instructions.strip()}"
    revised_html: str | None = None
    for _, groq_client in _groq_clients():
        for attempt in range(2):
            try:
                acquire_groq_slot()
                completion = groq_client.chat.completions.create(
                    model="openai/gpt-oss-120b",
                    messages=[
                        {"role": "system", "content": CHANGES_SYSTEM_PROMPT},
                        {"role": "user", "content": user_message},
                    ],
                    temperature=0.2,
                    max_completion_tokens=4096,
                )
                content = (completion.choices[0].message.content or "").strip()
                content = content.removeprefix("```html").removeprefix("```").removesuffix("```").strip()
                if content:
                    revised_html = content
                    break
            except Exception as exc:
                logger.warning("Module 6: request-changes attempt %d failed: %s", attempt, exc)
        if revised_html:
            break

    if not revised_html:
        return {"error": "Could not generate the revision — try again"}

    try:
        from googleapiclient.http import MediaIoBaseUpload

        service = _drive_service()
        media = MediaIoBaseUpload(BytesIO(revised_html.encode("utf-8")), mimetype="text/html", resumable=False)
        service.files().update(fileId=deliverable.drive_file_id, media_body=media).execute()
    except Exception as exc:
        logger.error("Module 6: failed to push revision to Drive for deliverable %s: %s", deliverable_id, exc, exc_info=True)
        return {"error": f"Saved the revision but failed to update the Drive doc: {exc}"}

    deliverable.content_html = revised_html
    db_session.commit()
    logger.info("Module 6: revised deliverable %s per user instructions", deliverable_id)
    return {"ok": True, "content_html": revised_html, "drive_link": deliverable.drive_link}


def approve_and_send_deliverable(deliverable_id: int, db_session) -> dict:
    """The only point in this whole workflow where the client sees anything:
    exports the CURRENT content_html as a PDF (a frozen snapshot — no edit
    history to expose, unlike sharing the live working Doc would), shares
    that PDF with the client, substitutes its link into the already-drafted
    email, and sends it. Irreversible — the frontend must confirm before
    calling this."""
    from backend.app.core.models import Deliverable, Client

    deliverable = db_session.get(Deliverable, deliverable_id)
    if not deliverable:
        return {"error": "Deliverable not found"}
    if not deliverable.content_html or not deliverable.drive_file_id:
        return {"error": "This deliverable hasn't been generated yet"}
    if deliverable.approved_at:
        return {"error": "This deliverable has already been sent to the client"}
    client = db_session.get(Client, deliverable.client_id)
    if not client or not client.email:
        return {"error": "Client has no email on file"}

    template = _template_for_step(deliverable.step)
    title_prefix = template[1] if template else deliverable.step

    try:
        service = _drive_service()

        pdf_bytes = service.files().export(fileId=deliverable.drive_file_id, mimeType="application/pdf").execute()

        from googleapiclient.http import MediaIoBaseUpload
        fields = _client_merge_fields(client)
        pdf_title = f"{title_prefix} — {fields['company_name']} — {fields['generated_date']}.pdf"
        folder_id = _find_or_create_client_folder(service, client)
        media = MediaIoBaseUpload(BytesIO(pdf_bytes), mimetype="application/pdf", resumable=False)
        pdf_file = service.files().create(
            body={"name": pdf_title, "parents": [folder_id]}, media_body=media, fields="id, webViewLink"
        ).execute()

        service.permissions().create(
            fileId=pdf_file["id"],
            body={"type": "user", "role": "reader", "emailAddress": client.email},
            sendNotificationEmail=False,
        ).execute()

        client_link = pdf_file.get("webViewLink", "")
        email_body = (deliverable.email_body or "").replace(LINK_PLACEHOLDER, client_link)
        _send_email(client.email, deliverable.email_subject or title_prefix, email_body)

        deliverable.client_doc_link = client_link
        deliverable.approved_at = datetime.now(timezone.utc)
        db_session.commit()
        logger.info("Module 6: approved + sent deliverable %s to %s", deliverable_id, client.email)
        return {"ok": True, "client_doc_link": client_link}
    except Exception as exc:
        logger.error("Module 6: approve/send failed for deliverable %s: %s", deliverable_id, exc, exc_info=True)
        db_session.rollback()
        deliverable.last_error = f"Approve/send failed: {exc}"[:500]
        db_session.commit()
        return {"error": str(exc)}


def _send_email(to_email: str, subject: str, body_text: str) -> None:
    import base64
    from email.message import EmailMessage as MimeEmailMessage
    from googleapiclient.discovery import build
    from backend.app.modules.email.repository import list_email_accounts
    from backend.app.modules.email.service import _build_google_credentials

    accounts = [a for a in list_email_accounts() if a.get("active")]
    if not accounts:
        raise RuntimeError("No connected Gmail account found to send from")

    creds = _build_google_credentials(accounts[0]["id"])
    service = build("gmail", "v1", credentials=creds, cache_discovery=False)

    msg = MimeEmailMessage()
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body_text)
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
    service.users().messages().send(userId="me", body={"raw": raw}).execute()


def generate_weekly_reports(db_session=None) -> dict:
    """FR-6.4: every Monday, for every active (non-paused) client — see
    FR-3.14's existing Paused-suppression convention."""
    if not settings.google_drive_root_folder_id:
        return {"skipped": True, "reason": "GOOGLE_DRIVE_ROOT_FOLDER_ID not configured"}

    from backend.app.core.models import Deliverable, Client

    close_session = db_session is None
    if close_session:
        from backend.app.core.database import get_session
        db_session = next(get_session())
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(days=WEEKLY_REPEAT_WINDOW_DAYS)
        clients = db_session.query(Client).filter(Client.status != "Paused").all()
        attempted = 0
        completed = 0
        for client in clients:
            recent = (
                db_session.query(Deliverable)
                .filter(
                    Deliverable.client_id == client.id,
                    Deliverable.step == WEEKLY_STEP_LABEL,
                    Deliverable.generated_at.isnot(None),
                    Deliverable.generated_at >= cutoff,
                )
                .first()
            )
            if recent:
                continue

            deliverable = Deliverable(client_id=client.id, step=WEEKLY_STEP_LABEL)
            db_session.add(deliverable)
            db_session.commit()
            db_session.refresh(deliverable)

            attempted += 1
            if _complete_deliverable(deliverable, client, db_session):
                completed += 1
        return {"skipped": False, "clients_checked": len(clients), "attempted": attempted, "completed": completed}
    finally:
        if close_session:
            db_session.close()
