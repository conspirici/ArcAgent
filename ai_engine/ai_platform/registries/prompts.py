from pydantic import BaseModel, Field
from typing import List, Dict, Optional
from datetime import datetime

class PromptMetadata(BaseModel):
    prompt_id: str
    version: str
    author: str = "System"
    model_compatibility: List[str]
    expected_schema: str
    temperature: float = 0.0
    tags: List[str]
    description: str
    evaluation_score: Optional[float] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)

class Prompt(BaseModel):
    metadata: PromptMetadata
    template: str # Jinja2 compatible string

class PromptRegistry:
    """
    Centralized store for all prompts used in the AI Platform.
    Enforces metadata tracking, versioning, and prevents hardcoded prompts in logic.
    """
    _prompts: Dict[str, Prompt] = {}
    
    @classmethod
    def register(cls, prompt: Prompt):
        cls._prompts[prompt.metadata.prompt_id] = prompt
        
    @classmethod
    def get(cls, prompt_id: str) -> Prompt:
        if prompt_id not in cls._prompts:
            raise KeyError(f"Prompt '{prompt_id}' not found in registry.")
        return cls._prompts[prompt_id]

# Pre-registering standard prompts
PromptRegistry.register(Prompt(
    metadata=PromptMetadata(
        prompt_id="extract_company_v1",
        version="1.0.0",
        model_compatibility=["llama-3.1-8b-instant", "gpt-4o", "claude-3-5-sonnet"],
        expected_schema="CompanyProfile",
        temperature=0.0,
        tags=["extraction", "company", "firmographics"],
        description="Extracts core company firmographics from normalized markdown."
    ),
    template=\"\"\"
    Extract the following information from the provided text into a strict JSON object:
    - company_name
    - emails (list)
    - phones (list)
    - social_links (list)
    - description

    Content:
    {{ content }}
    \"\"\"
))
