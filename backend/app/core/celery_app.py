from celery import Celery
from celery.schedules import crontab
from backend.app.core.settings import settings
import logging

logger = logging.getLogger(__name__)

celery_app = Celery(
    "arcagent",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["backend.app.modules.orchestration.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    worker_hijack_root_logger=False,
)

# SDD Section 5: The orchestration layer executes the following sequence once daily
# Module 5: Calendar watcher short-interval check
celery_app.conf.beat_schedule = {
    "daily_orchestration_run": {
        "task": "backend.app.modules.orchestration.tasks.run_daily_orchestration",
        "schedule": crontab(hour=7, minute=0), # 07:00 daily
    },
    "calendar_watcher_check": {
        "task": "backend.app.modules.orchestration.tasks.run_calendar_watcher",
        "schedule": 1800.0, # Every 30 minutes
    },
    "hold_reminders_check": {
        "task": "backend.app.modules.orchestration.tasks.check_hold_reminders",
        "schedule": 3600.0, # Every hour
    },
    "weekly_product_monitor": {
        "task": "backend.app.modules.orchestration.tasks.run_weekly_product_monitor",
        "schedule": crontab(hour=3, minute=0, day_of_week=0),  # Every Sunday at 3:00 AM
    },
    "weekly_status_reports": {
        "task": "backend.app.modules.orchestration.tasks.run_weekly_status_reports",
        "schedule": crontab(hour=6, minute=0, day_of_week=1),  # Every Monday at 6:00 AM (Module 6, FR-6.4)
    },
}

if __name__ == '__main__':
    celery_app.start()
