from pydantic import BaseModel
from typing import Dict, Any
from .validation import ValidationPipeline

class ConfidenceEngine:
    """
    Computes a multi-dimensional confidence vector to evaluate whether the pipeline 
    has succeeded, or if a retry/human-in-the-loop is required.
    """
    
    @staticmethod
    def evaluate(model: BaseModel) -> Dict[str, Any]:
        # 1. Schema Confidence (Implicitly 1.0 if Pydantic successfully instantiated)
        schema_confidence = 1.0
        
        # 2. Business Logic Confidence
        field_scores = ValidationPipeline.business_validation(model)
        
        if field_scores:
            business_logic_confidence = sum(field_scores.values()) / len(field_scores)
        else:
            business_logic_confidence = 0.0
            
        # 3. Overall Score (Weighted average, or in this case, direct average)
        overall_score = (schema_confidence + business_logic_confidence) / 2.0
        
        return {
            "field_confidence": field_scores,
            "schema_confidence": schema_confidence,
            "business_logic_confidence": business_logic_confidence,
            "overall_score": overall_score
        }
