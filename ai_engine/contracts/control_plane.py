from pydantic import BaseModel, Field
from typing import List, Optional, Any, Dict
import datetime
from .core import ExecutionContext

class SubGoal(BaseModel):
    id: str
    description: str
    status: str = "pending" # pending, active, completed, failed
    parent_goal_id: Optional[str] = None

class GoalContract(BaseModel):
    """
    Issued by the Goal Manager to the Planner.
    Defines the current chunk of work that needs a strategy.
    """
    context: ExecutionContext
    active_subgoal: SubGoal
    completed_subgoals: List[SubGoal] = Field(default_factory=list)
    pending_subgoals: List[SubGoal] = Field(default_factory=list)
    past_observations: List[Dict[str, Any]] = Field(default_factory=list)
    
class CapabilityRequest(BaseModel):
    """
    A request to the Capability Bus.
    """
    capability_name: str # e.g. "ExtractTable", "Navigate"
    arguments: Dict[str, Any]
    target_worker: Optional[str] = None # E.g. "WebRuntime", "ExtractionWorker"

class PlanContract(BaseModel):
    """
    Issued by the Planner down to the Capability Bus / Action Planner.
    Represents the concrete sequence of capabilities to execute.
    """
    context: ExecutionContext
    goal_id: str
    capabilities: List[CapabilityRequest]
    reasoning: str
    confidence: float
