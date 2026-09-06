from pydantic import BaseModel, Field
from typing import Dict, Any, Optional
import datetime
from .core import ExecutionContext
from .control_plane import CapabilityRequest

class ExecutionContract(BaseModel):
    """
    Issued to a Runtime (e.g. WebRuntime, API Runtime) or Worker.
    Represents the exact command to execute.
    """
    context: ExecutionContext
    capability: CapabilityRequest
    
class ObservationContract(BaseModel):
    """
    Returned by a Runtime after execution.
    Contains the result, latency, and any new state.
    """
    context: ExecutionContext
    capability_name: str
    success: bool
    result_data: Dict[str, Any]
    error_message: Optional[str] = None
    latency_ms: float
    timestamp: datetime.datetime = Field(default_factory=lambda: datetime.datetime.now(datetime.timezone.utc))
