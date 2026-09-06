import hashlib
from typing import Optional
from scraper.redis_utils import RedisManager

class SemanticCache:
    """
    Wraps the Model Router to prevent redundant LLM calls for identical prompts.
    Drastically reduces API costs for retries or identical payloads.
    """
    @staticmethod
    async def get(prompt: str) -> Optional[str]:
        client = await RedisManager.get_client()
        prompt_hash = hashlib.sha256(prompt.encode('utf-8')).hexdigest()
        cached = await client.get(f"llm_cache:{prompt_hash}")
        if cached:
            return cached.decode('utf-8') if isinstance(cached, bytes) else cached
        return None
        
    @staticmethod
    async def set(prompt: str, response: str, ttl: int = 86400):
        client = await RedisManager.get_client()
        prompt_hash = hashlib.sha256(prompt.encode('utf-8')).hexdigest()
        await client.set(f"llm_cache:{prompt_hash}", response, ex=ttl)
