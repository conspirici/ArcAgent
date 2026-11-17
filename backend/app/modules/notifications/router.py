import logging
from typing import Any
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import select, desc, update

from backend.app.core.database import get_session
from backend.app.core.models import Notification

logger = logging.getLogger(__name__)

router = APIRouter()

@router.get("")
def list_notifications(limit: int = 50, session: Session = Depends(get_session)) -> dict[str, Any]:
    objs = session.execute(
        select(Notification).order_by(desc(Notification.created_at)).limit(limit)
    ).scalars().all()
    
    result = []
    for obj in objs:
        result.append({
            "id": obj.id,
            "title": obj.title,
            "message": obj.message,
            "type": obj.type,
            "action_url": obj.action_url,
            "is_read": obj.is_read,
            "created_at": obj.created_at.isoformat() if obj.created_at else None,
        })
    return {"notifications": result}

@router.patch("/{notification_id}/read")
def mark_notification_read(notification_id: int, session: Session = Depends(get_session)) -> dict[str, Any]:
    obj = session.execute(select(Notification).where(Notification.id == notification_id)).scalars().first()
    if obj:
        obj.is_read = True
        session.commit()
    return {"ok": True}

@router.post("/mark-all-read")
def mark_all_notifications_read(session: Session = Depends(get_session)) -> dict[str, Any]:
    session.execute(update(Notification).where(Notification.is_read == False).values(is_read=True))
    session.commit()
    return {"ok": True}
