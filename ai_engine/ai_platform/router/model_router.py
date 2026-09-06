from abc import ABC, abstractmethod
from pydantic import BaseModel
from typing import Type, Any, Dict, Tuple, Union
import os
import json
import logging
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("ModelRouter")

class BaseLLMProvider(ABC):
    def __init__(self, model_name: str, cost_per_1k_tokens: float):
        self.model_name = model_name
        self.cost_per_1k_tokens = cost_per_1k_tokens
        
    @abstractmethod
    async def generate(self, prompt: str, schema: Union[Type[BaseModel], dict]) -> Tuple[Any, dict]:
        pass

class GroqProvider(BaseLLMProvider):
    def __init__(self, model_name: str = "llama-3.1-8b-instant", cost: float = 0.05):
        super().__init__(model_name, cost)
        # We lazy load to avoid blowing up if API key is missing during import
        self.api_key = os.getenv("GROQ_API_KEY")
        
    async def generate(self, prompt: str, schema: Union[Type[BaseModel], dict]) -> Tuple[Any, dict]:
        if not self.api_key:
            logger.warning("GROQ_API_KEY not set. Mocking LLM response.")
            # For local dev without API keys, return an empty instance of the schema
            result = schema.model_construct() if hasattr(schema, "model_construct") else {}
            return result, {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20}
            
        from groq import AsyncGroq
        client = AsyncGroq(api_key=self.api_key)
        
        schema_json = json.dumps(schema.model_json_schema()) if hasattr(schema, "model_json_schema") else json.dumps(schema)
        
        response = await client.chat.completions.create(
            model=self.model_name,
            messages=[
                {"role": "system", "content": f"You are a precise data extraction API. Output ONLY valid JSON matching the expected schema. JSON Schema: {schema_json}"},
                {"role": "user", "content": prompt}
            ],
            temperature=0.0,
            response_format={"type": "json_object"}
        )
        content = response.choices[0].message.content
        usage = response.usage
        usage_stats = {
            "prompt_tokens": usage.prompt_tokens if usage else 0,
            "completion_tokens": usage.completion_tokens if usage else 0,
            "total_tokens": usage.total_tokens if usage else 0,
        }
        
        if hasattr(schema, "model_validate_json"):
            return schema.model_validate_json(content), usage_stats
        else:
            return json.loads(content), usage_stats

class ModelRouter:
    """
    Strategy layer for LLM invocation.
    Handles fallback logic (e.g. Premium -> Cheap -> Local)
    """
    _providers = {
        "cheap": GroqProvider(model_name="llama-3.1-8b-instant", cost=0.05),
        "premium": GroqProvider(model_name="llama-3.3-70b-versatile", cost=0.60)
    }
    
    @classmethod
    async def execute(cls, prompt: str, schema: Union[Type[BaseModel], dict], budget_tier: str = "cheap") -> Tuple[Any, dict]:
        provider = cls._providers.get(budget_tier, cls._providers["cheap"])
        last_error = None
        for attempt in range(3):
            try:
                logger.info(f"Routing request to {provider.model_name} (Tier: {budget_tier}, Attempt: {attempt + 1})")
                return await provider.generate(prompt, schema)
            except Exception as e:
                last_error = e
                logger.error(f"Provider {provider.model_name} failed (attempt {attempt + 1}): {e}")
                if attempt < 2:
                    import asyncio
                    await asyncio.sleep(2 ** attempt)  # 1s, 2s backoff
        # Final fallback to cheap if premium failed
        if budget_tier == "premium":
            logger.info("All premium attempts failed. Falling back to cheap tier...")
            try:
                return await cls._providers["cheap"].generate(prompt, schema)
            except Exception as e:
                logger.error(f"Cheap fallback also failed: {e}")
        raise last_error
