"""In-app notifications (the bell): the one writer every module uses."""
import logging

from backend.app.core.models import Notification

logger = logging.getLogger(__name__)


def create_notification(title: str, message: str, type: str, action_url: str = None) -> None:
    """Adds one item to the in-app bell. Called from request handlers and
    Celery jobs alike, so it never raises: a failed notification must not
    fail the job that produced it."""
    from backend.app.core.database import SessionLocal

    session = SessionLocal()
    try:
        session.add(Notification(
            title=title,
            message=message,
            type=type,
            action_url=action_url,
            is_read=False,
        ))
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.warning("Failed to create notification %r: %s", title, exc)
    finally:
        session.close()
