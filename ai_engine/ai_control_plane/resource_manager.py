import logging
from ai_engine.contracts.core import Budget, ExecutionContext

logger = logging.getLogger("ai_control_plane.resource_manager")

class ResourceManager:
    """
    Tracks and manages Budget (cost, tokens, retries) for ExecutionContexts.
    """
    def __init__(self):
        pass

    def check_budget(self, context: ExecutionContext, estimated_cost: float = 0.0, estimated_tokens: int = 0) -> bool:
        """
        Checks if the context has enough budget for the upcoming operation.
        """
        b = context.budget
        if b.current_cost_usd + estimated_cost > b.max_cost_usd:
            logger.warning(f"[ResourceManager] Budget exceeded cost limit. Max: {b.max_cost_usd}, Current: {b.current_cost_usd}, Requested: {estimated_cost}")
            return False
        
        if b.current_tokens + estimated_tokens > b.max_tokens:
            logger.warning(f"[ResourceManager] Budget exceeded token limit. Max: {b.max_tokens}, Current: {b.current_tokens}, Requested: {estimated_tokens}")
            return False
            
        return True

    def consume(self, context: ExecutionContext, cost: float = 0.0, tokens: int = 0) -> bool:
        """
        Consumes budget from the context. Returns False if it exceeds limits (though it still adds it for tracking).
        """
        context.budget.current_cost_usd += cost
        context.budget.current_tokens += tokens
        
        return self.check_budget(context)
        
    def use_retry(self, context: ExecutionContext) -> bool:
        """
        Increments the retry counter and returns True if retries are still available.
        """
        b = context.budget
        if b.retries_used >= b.max_retries:
            logger.warning(f"[ResourceManager] Max retries reached. Max: {b.max_retries}")
            return False
            
        b.retries_used += 1
        return True
