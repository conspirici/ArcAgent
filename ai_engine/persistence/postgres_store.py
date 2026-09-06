import asyncpg
import os
import logging
from typing import Dict, Any, List

logger = logging.getLogger("persistence.postgres")

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://user:password@localhost:5432/arcagent")

class PostgresStore:
    """
    Handles Long-Term Memory, Knowledge Layer, and Relational state.
    """
    _pool = None

    @classmethod
    async def get_pool(cls):
        if cls._pool is None:
            cls._pool = await asyncpg.create_pool(DATABASE_URL)
        return cls._pool

    @classmethod
    async def init_db(cls):
        pool = await cls.get_pool()
        async with pool.acquire() as conn:
            # Create Knowledge Table
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS organizational_knowledge (
                    id SERIAL PRIMARY KEY,
                    domain VARCHAR(255) NOT NULL,
                    key VARCHAR(255) NOT NULL,
                    value JSONB NOT NULL,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(domain, key)
                )
            """)
            logger.info("Postgres Knowledge Schema verified.")

    @classmethod
    async def save_knowledge(cls, domain: str, key: str, value: Dict[str, Any]):
        """
        Saves organizational knowledge (e.g., 'Amazon login pattern').
        """
        pool = await cls.get_pool()
        async with pool.acquire() as conn:
            import json
            await conn.execute("""
                INSERT INTO organizational_knowledge (domain, key, value)
                VALUES ($1, $2, $3)
                ON CONFLICT (domain, key) 
                DO UPDATE SET value = EXCLUDED.value, updated_at = CURRENT_TIMESTAMP
            """, domain, key, json.dumps(value))

    @classmethod
    async def get_knowledge(cls, domain: str, key: str) -> Dict[str, Any]:
        pool = await cls.get_pool()
        async with pool.acquire() as conn:
            import json
            row = await conn.fetchrow("""
                SELECT value FROM organizational_knowledge WHERE domain = $1 AND key = $2
            """, domain, key)
            if row:
                return json.loads(row['value'])
            return {}
