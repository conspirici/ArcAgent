from typing import Dict, Any
from .preparation.normalizer import ArtifactNormalizer
from .preparation.classifier import DocumentClassifier
from .engine.planner import PlannerAndCostEngine
from .registries.workflows import WorkflowRegistry
from .capabilities.extraction import EntityExtraction
from .engine.confidence import ConfidenceEngine
import logging

logger = logging.getLogger("PipelineExecutor")

class PipelineExecutor:
    """
    Coordinates the high-level handoff between the Gateway, LangGraph workflows, and Persistence.
    It does not contain hardcoded reasoning, but stitches the capabilities together.
    """
    
    @staticmethod
    async def execute(job_id: str, raw_html: str, source_url: str) -> Dict[str, Any]:
        logger.info(f"[{job_id}] 1. Normalizing artifact...")
        normalized_data = ArtifactNormalizer.normalize(raw_html, source_url)
        
        logger.info(f"[{job_id}] 2. Classifying document...")
        doc_class = DocumentClassifier.classify(normalized_data)
        logger.info(f"[{job_id}] Classified as: {doc_class}")
        
        logger.info(f"[{job_id}] 3. Planning execution strategy...")
        plan = PlannerAndCostEngine.create_execution_plan(normalized_data, doc_class)
        logger.info(f"[{job_id}] Plan generated: {plan}")
        
        logger.info(f"[{job_id}] 4. Loading Workflow ({plan['workflow']})...")
        try:
            workflow_runner = WorkflowRegistry.get_workflow(plan["workflow"])
        except KeyError:
            # Fallback MVP pipeline if a LangGraph graph isn't registered yet
            logger.warning(f"Workflow '{plan['workflow']}' not found. Falling back to default Entity Extraction.")
            
            async def fallback_runner():
                extracted = await EntityExtraction.run(
                    markdown=normalized_data["markdown"],
                    budget_tier=plan["budget_tier"]
                )
                confidence = ConfidenceEngine.evaluate(extracted)
                return {"data": extracted.model_dump(), "confidence": confidence}
                
            workflow_runner = fallback_runner
            
        logger.info(f"[{job_id}] 5. Executing Workflow...")
        result = await workflow_runner()
        
        logger.info(f"[{job_id}] Workflow Complete. Confidence Score: {result.get('confidence', {}).get('overall_score')}")
        return result
