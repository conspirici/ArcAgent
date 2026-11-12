import logging
from typing import Dict, Any, Optional

from ai_engine.contracts import ExecutionContext
from ai_engine.persistence.redis_store import RedisStore

logger = logging.getLogger("ai_control_plane.checkpoint")

class CheckpointEngine:
    """
    Saves and restores the state of the AI-OS execution loop.
    Called by the Goal Manager or Planner before executing a capability, 
    and updated by the Reflection Engine upon success.
    """
    
    @classmethod
    async def create_checkpoint(cls, context: ExecutionContext, state_snapshot: Dict[str, Any]) -> str:
        """
        Takes a snapshot of the execution.
        """
        checkpoint_id = await RedisStore.save_checkpoint(context, state_snapshot)
        logger.info(f"[CheckpointEngine] Created checkpoint: {checkpoint_id}")
        return checkpoint_id
        
    @classmethod
    async def resume_checkpoint(cls, checkpoint_id: str) -> Optional[Dict[str, Any]]:
        """
        Loads a snapshot if the system crashed and needs to recover.
        """
        data = await RedisStore.load_checkpoint(checkpoint_id)
        if data:
            logger.info(f"[CheckpointEngine] Resumed checkpoint: {checkpoint_id}")
            return data
        logger.warning(f"[CheckpointEngine] Checkpoint not found: {checkpoint_id}")
        return None
