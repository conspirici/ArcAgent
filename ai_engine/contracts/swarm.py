from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
from datetime import datetime

class ExtractionSchema(BaseModel):
    name: str = Field(description="Name of the entity type being extracted")
    description: Optional[str] = Field(None, description="Description of the entity")
    fields: Dict[str, Any] = Field(description="JSON schema object describing the properties to extract")

class SwarmJob(BaseModel):
    job_id: str
    user_id: Optional[str] = None
    prompt: str
    seed_url: str
    status: str
    phase: str
    output_format: str
    budget: Dict[str, Any] = Field(default_factory=dict)
    stats: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    completed_at: Optional[datetime] = None
    error: Optional[str] = None
    result_file_url: Optional[str] = None

class EntityRecord(BaseModel):
    record_id: str
    job_id: str
    source_url: str
    canonical_url: Optional[str] = None
    data: Dict[str, Any]
    validation_warnings: Optional[List[str]] = None
    raw_html: Optional[str] = None
    extracted_at: datetime

class PageTask(BaseModel):
    url: str
    job_id: str
    status: str = "pending"
    depth: int = 0
