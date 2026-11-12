from typing import Dict, Any
import logging
from scraper.db import Database

logger = logging.getLogger("PersistenceService")

class PersistenceService:
    """
    Decoupled service exclusively responsible for writing highly-confident Pydantic models to PostgreSQL.
    It sits at the very end of the AI Platform pipeline.
    """
    
    @staticmethod
    async def save(job_id: str, source_url: str, domain: str, pipeline_result: Dict[str, Any]) -> bool:
        confidence = pipeline_result.get("confidence", {})
        overall_score = confidence.get("overall_score", 0.0)
        
        # In a real enterprise system, a low score might get routed to a human review queue
        if overall_score < 0.7:
            logger.warning(f"Discarding result for {source_url} due to low confidence ({overall_score})")
            return False
            
        data = pipeline_result.get("data", {})
        
        try:
            # We reuse the existing Infrastructure DB method, maintaining separation of concerns
            added = await Database.add_lead(job_id, source_url, domain, data)
            if added:
                logger.info(f"Successfully persisted highly-confident lead for {domain} (Score: {overall_score})")
            else:
                logger.info(f"Duplicate lead detected and ignored for {domain}")
            return added
            
        except Exception as e:
            logger.error(f"Failed to persist pipeline result: {e}")
            return False
