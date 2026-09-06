from pydantic import BaseModel, Field
from typing import List, Dict, Any, Type
import logging
from ..router.model_router import ModelRouter
from ..router.cache import SemanticCache
from ..registries.prompts import PromptRegistry

logger = logging.getLogger("EntityExtraction")

# Defining schemas that the capabilities expect
class CompanyProfile(BaseModel):
    company_name: str
    emails: List[str] = Field(default_factory=list)
    phones: List[str] = Field(default_factory=list)
    social_links: List[str] = Field(default_factory=list)
    description: str

class EntityExtraction:
    """
    Capability: Extracts structured entities from normalized text.
    Abstracts away the prompt formatting and caching layers from the workflow.
    """
    @staticmethod
    async def run(markdown: str, expected_schema: Type[BaseModel] = CompanyProfile, budget_tier: str = "cheap") -> BaseModel:
        # Get versioned prompt
        prompt_def = PromptRegistry.get("extract_company_v1")
        
        # Hydrate prompt (MVP string replace, future Jinja2)
        # We enforce a hard crop to prevent context length explosion for now
        final_prompt = prompt_def.template.replace("{{ content }}", markdown[:15000])
        
        # Semantic Caching Layer
        cached_result = await SemanticCache.get(final_prompt)
        if cached_result:
            logger.info("Semantic Cache Hit. Returning cached structured data.")
            return expected_schema.model_validate_json(cached_result)
            
        # Router Layer
        result = await ModelRouter.execute(final_prompt, expected_schema, budget_tier=budget_tier)
        
        # Store in Cache for future identical requests
        await SemanticCache.set(final_prompt, result.model_dump_json())
        
        return result
