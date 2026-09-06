from pydantic import BaseModel, Field
from datetime import datetime
from typing import Any, Dict, Optional
import logging

logger = logging.getLogger("AIEventBus")

class AIEvent(BaseModel):
    event_type: str
    job_id: str
    trace_id: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    payload: Dict[str, Any]

class AIEventBus:
    """
    Central event bus for observability.
    Decoupled from RabbitMQ job orchestration. 
    Used strictly for granular state tracking (Cache hits, fallbacks, validation failures).
    """
    @classmethod
    async def emit(cls, event: AIEvent):
        # MVP: Log to standard output which gets shipped to Loki via Docker.
        # Future: Push to Kafka or Redis Pub/Sub if stream processing is needed.
        logger.info(f"[AI_EVENT] {event.event_type} | Job: {event.job_id} | Payload: {event.payload}")
