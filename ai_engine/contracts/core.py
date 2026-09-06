from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
import uuid
import datetime

class Identity(BaseModel):
    """
    Represents a persistent session/identity.
    In the future, this will map to cookies, JWTs, proxies, and fingerprints.
    """
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    account_name: Optional[str] = None
    role: Optional[str] = None

class Budget(BaseModel):
    """
    Represents the operational budget for a specific context.
    """
    max_cost_usd: float = 1.0
    max_tokens: int = 100000
    max_retries: int = 3
    current_cost_usd: float = 0.0
    current_tokens: int = 0
    retries_used: int = 0

class CheckpointState(BaseModel):
    """
    Points to a persistent state (in Postgres/Redis) for crash recovery.
    """
    checkpoint_id: Optional[str] = None
    step_index: int = 0

class ExecutionContext(BaseModel):
    """
    The global state object passed to every layer of the AI-OS.
    No hidden global variables. Everything needed to make a decision is here.
    """
    trace_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    tenant_id: str = "default"
    
    # What are we trying to achieve?
    goal: str
    
    # Who are we acting as?
    identity: Identity = Field(default_factory=Identity)
    
    # What constraints do we have?
    budget: Budget = Field(default_factory=Budget)
    permissions: List[str] = Field(default_factory=list)
    
    # Where are we in the execution loop?
    checkpoint: CheckpointState = Field(default_factory=CheckpointState)
    
    # Global organizational memory/feature flags
    feature_flags: Dict[str, bool] = Field(default_factory=dict)
    
    created_at: datetime.datetime = Field(default_factory=lambda: datetime.datetime.now(datetime.timezone.utc))

class WorkflowRequest(BaseModel):
    """
    The initial request hitting the Application Layer (API).
    """
    workflow_name: str
    goal: str
    tenant_id: Optional[str] = "default"
    parameters: Dict[str, Any] = Field(default_factory=dict)
