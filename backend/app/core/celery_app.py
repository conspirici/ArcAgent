"""Celery app: Redis broker/backend, two queues, and the beat schedule.

Queues:
- `default`  — orchestration, email, CRM, calendar and deliverable jobs.
               Consumed by the slim `worker` service.
- `browser`  — anything that may launch Chromium (Competitor Intelligence
               scrapes, retries, the browser health check). Consumed only by
               the Playwright-equipped `worker-browser` service, so the API
               and default worker images stay small.
"""
import logging

from celery import Celery
from celery.schedules import crontab
from celery.signals import worker_ready

from backend.app.core.settings import settings

logger = logging.getLogger(__name__)

BROWSER_QUEUE = "browser"
DEFAULT_QUEUE = "default"

celery_app = Celery(
    "arcagent",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=[
        "backend.app.modules.orchestration.tasks",
        "backend.app.modules.intelligence.tasks",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    worker_hijack_root_logger=False,
    task_default_queue=DEFAULT_QUEUE,
    task_routes={"intelligence.*": {"queue": BROWSER_QUEUE}},
    # Long scrapes: hand out one task at a time and only ack once finished,
    # so a worker killed mid-run (redeploy, OOM) gives the task back.
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    # Redis redelivers unacked tasks after this; must exceed the longest
    # scrape or a still-running task gets duplicated.
    broker_transport_options={"visibility_timeout": 6 * 3600},
    result_expires=24 * 3600,
)

# SDD Section 5: the orchestration layer executes its sequence once daily;
# the rest are the short-interval and weekly jobs.
celery_app.conf.beat_schedule = {
    "daily_orchestration_run": {
        "task": "orchestration.run_daily_orchestration",
        "schedule": crontab(hour=7, minute=0),  # 07:00 daily
    },
    "calendar_watcher_check": {
        "task": "orchestration.run_calendar_watcher",
        "schedule": 1800.0,  # every 30 minutes
    },
    "hold_reminders_check": {
        "task": "orchestration.check_hold_reminders",
        "schedule": 3600.0,  # hourly
    },
    "weekly_product_monitor": {
        "task": "intelligence.weekly_product_monitor",
        "schedule": crontab(hour=3, minute=0, day_of_week=0),  # Sunday 03:00
    },
    "weekly_status_reports": {
        "task": "orchestration.run_weekly_status_reports",
        "schedule": crontab(hour=6, minute=0, day_of_week=1),  # Monday 06:00 (Module 6, FR-6.4)
    },
}


@worker_ready.connect
def _fail_orphaned_runs(**_kwargs) -> None:
    """On worker (re)start, fail scrape runs whose heartbeat went stale while
    the worker was down. Age-based, so it's safe in any worker and never
    touches a run another live worker is still heartbeating."""
    try:
        from backend.app.modules.intelligence.repository import fail_stale_runs

        failed = fail_stale_runs()
        if failed:
            logger.warning("Marked %d interrupted extraction run(s) as failed", failed)
    except Exception as exc:
        logger.warning("Stale-run sweep failed: %s", exc)


if __name__ == "__main__":
    celery_app.start()
