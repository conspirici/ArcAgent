import redis.asyncio as redis
import os
import json
import logging
from typing import Optional, Dict, Any

from ai_engine.contracts import ExecutionContext

logger = logging.getLogger("persistence.redis")

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

class RedisStore:
    """
    Handles fast, transient memory and Checkpoints for the AI-OS.
    """
    _client = None

    @classmethod
    async def get_client(cls):
        if cls._client is None:
            cls._client = redis.from_url(REDIS_URL, decode_responses=True)
        return cls._client

    @classmethod
    async def save_checkpoint(cls, context: ExecutionContext, state_data: Dict[str, Any]) -> str:
        """
        Saves the current operational state so a workflow can resume if a crash occurs.
        """
        client = await cls.get_client()
        checkpoint_id = f"chkpt:{context.trace_id}:{context.checkpoint.step_index}"
        
        payload = {
            "context": context.model_dump(),
            "state_data": state_data
        }
        
        # Expire checkpoints after 24 hours to prevent memory leaks
        await client.setex(checkpoint_id, 86400, json.dumps(payload))
        logger.debug(f"Saved Checkpoint: {checkpoint_id}")
        return checkpoint_id

    @classmethod
    async def load_checkpoint(cls, checkpoint_id: str) -> Optional[Dict[str, Any]]:
        client = await cls.get_client()
        data = await client.get(checkpoint_id)
        if data:
            return json.loads(data)
        return None
