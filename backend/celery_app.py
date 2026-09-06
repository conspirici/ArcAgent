from celery import Celery
from celery.schedules import crontab
from backend.settings import settings
import logging

logger = logging.getLogger(__name__)

celery_app = Celery(
    "arcagent",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["backend.tasks"],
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
        "task": "backend.tasks.run_daily_orchestration",
        "schedule": crontab(hour=7, minute=0), # 07:00 daily
    },
    "calendar_watcher_check": {
        "task": "backend.tasks.run_calendar_watcher",
        "schedule": 1800.0, # Every 30 minutes
    },
}

if __name__ == '__main__':
    celery_app.start()
