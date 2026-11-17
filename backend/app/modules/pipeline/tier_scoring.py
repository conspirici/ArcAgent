"""
tier_scoring.py
Shared Tier Scorer (SDD §3.5): a single 4-factor scoring function used by
both Module 3's daily client re-score (FR-T.1/T.2) and Module 4's initial
new-lead score (FR-4.2). Defined exactly once so the two callers can't drift.

score = time_in_program_pts + steps_completed_pts
      + revenue_activity_pts + contact_frequency_pts   (each 0-3, total 0-12)
tier  = 1 if score <= 3, 2 if <= 6, 3 if <= 9, else 4    (FR-T.1)

Revenue/deal activity has no data source in this schema yet — there is no
`orders`/`proposals`-with-value table (SDD §4 lists no such table) — so that
factor always scores 0 until one exists. This is a documented gap, not a bug.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from backend.app.core.logging_utils import get_logger

logger = get_logger("arcagent.tier_scoring")


def _score_time_in_program(entered_at: datetime | None, now: datetime | None = None) -> int:
    if not entered_at:
        return 0
    now = now or datetime.now(timezone.utc)
    if entered_at.tzinfo is None:
        entered_at = entered_at.replace(tzinfo=timezone.utc)
    days = (now - entered_at).days
    if days <= 30:
        return 0
    if days <= 90:
        return 1
    if days <= 365:
        return 2
    return 3


def _score_steps_completed(completed_steps: list[str] | None, total_steps: int = 7) -> int:
    n = min(len(completed_steps or []), total_steps)
    if n <= 1:
        return 0
    if n <= 3:
        return 1
    if n <= 5:
        return 2
    return 3


def _score_revenue_activity() -> int:
    # No orders/revenue table exists yet — always 0 until that data source is built.
    return 0


def _score_contact_frequency(contacts_last_30d: int) -> int:
    if contacts_last_30d <= 0:
        return 0
    if contacts_last_30d <= 2:
        return 1
    if contacts_last_30d <= 5:
        return 2
    return 3


def tier_for_score(score: int) -> int:
    if score <= 3:
        return 1
    if score <= 6:
        return 2
    if score <= 9:
        return 3
    return 4


@dataclass(slots=True)
class TierResult:
    score: int
    tier: int
    breakdown: dict[str, int]


def score(
    *,
    entered_at: datetime | None,
    completed_steps: list[str] | None,
    contacts_last_30d: int,
    total_steps: int = 7,
    now: datetime | None = None,
) -> TierResult:
    """Computes score/tier for either a Client (entered_at=created_at,
    completed_steps=Client.completed_steps) or a new Lead (entered_at=now,
    completed_steps=None)."""
    breakdown = {
        "time_in_program": _score_time_in_program(entered_at, now),
        "steps_completed": _score_steps_completed(completed_steps, total_steps),
        "revenue_activity": _score_revenue_activity(),
        "contact_frequency": _score_contact_frequency(contacts_last_30d),
    }
    total = sum(breakdown.values())
    return TierResult(score=total, tier=tier_for_score(total), breakdown=breakdown)


def is_highest_priority(client) -> bool:
    """FR-O.4: Tier 4 clients and clients in Step 6 (Expansion) are flagged
    highest priority in every output that carries a priority concept."""
    if client is None:
        return False
    return client.tier == 4 or client.current_step == "Expansion"


def rescore_all_clients(db_session=None) -> dict:
    """
    FR-T.2: re-score every active client daily and alert when a client's
    tier changes. Called by the daily orchestration task (backend/tasks.py).

    Paused clients (FR-3.14) are skipped, matching how they're already
    suppressed from the rest of Module 3's daily reporting.
    """
    from backend.app.core.models import Alert, Client, EmailMessage
    from backend.app.modules.notifications.service import create_notification

    close_session = db_session is None
    if close_session:
        from backend.app.core.database import get_session
        db_session = next(get_session())

    try:
        now = datetime.now(timezone.utc)
        thirty_days_ago = now - timedelta(days=30)

        clients = db_session.query(Client).filter(Client.status != "Paused").all()
        rescored = 0
        changed = 0
        for client in clients:
            contacts_last_30d = (
                db_session.query(EmailMessage)
                .filter(
                    EmailMessage.sender_email == client.email,
                    EmailMessage.received_at >= thirty_days_ago,
                )
                .count()
            )
            result = score(
                entered_at=client.created_at,
                completed_steps=client.completed_steps,
                contacts_last_30d=contacts_last_30d,
                now=now,
            )
            rescored += 1
            previous_tier = client.tier
            client.tier_score = result.score
            if previous_tier != result.tier:
                client.tier = result.tier
                changed += 1
                try:
                    label = client.company_name or client.contact_name or client.email
                    create_notification(
                        title=f"Client tier changed: {label}",
                        message=(
                            f"{label} moved from Tier {previous_tier or 'unset'} to "
                            f"Tier {result.tier} (score {result.score}/12)."
                        ),
                        type="TIER_CHANGE",
                        action_url="/pipeline",
                    )
                except Exception as exc:
                    logger.warning("FR-T.2: failed to raise tier-change alert for %s: %s", client.email, exc)

                # Design decision #9: also record this as an Alert row (resolved
                # immediately — a tier change is a point-in-time event, not an
                # ongoing condition) so the digest's alert-table read can find
                # "today's" tier changes without a second query mechanism.
                now_ts = datetime.now(timezone.utc)
                db_session.add(Alert(
                    entity_type="CLIENT", entity_id=client.id, alert_type="tier_changed",
                    raised_at=now_ts, resolved_at=now_ts,
                ))

        db_session.commit()
        logger.info("Tier re-score: %d clients scored, %d tier changes.", rescored, changed)
        return {"rescored": rescored, "tier_changes": changed}
    except Exception as exc:
        db_session.rollback()
        logger.error("Tier re-score failed: %s", exc, exc_info=True)
        return {"error": str(exc)}
    finally:
        if close_session:
            db_session.close()
