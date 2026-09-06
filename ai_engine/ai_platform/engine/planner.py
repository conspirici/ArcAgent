from typing import Dict, Any

class PlannerAndCostEngine:
    """
    Evaluates budget constraints and artifact size to determine the execution strategy.
    Optimizes for cost before quality when appropriate.
    """
    @staticmethod
    def create_execution_plan(normalized_data: Dict[str, Any], document_class: str) -> Dict[str, Any]:
        markdown = normalized_data.get("markdown", "")
        length = len(markdown)
        
        # Cost Engine Rules
        budget_tier = "cheap"
        chunking_required = False
        
        if length > 50000:
            # If the context is huge, enforce chunking to avoid massive prompt costs
            # and keep the model in the "cheap" tier for the chunks.
            chunking_required = True
            budget_tier = "cheap" 
        elif document_class == "LegalDocument":
            # High precision required, splurge on premium model
            chunking_required = False
            budget_tier = "premium"
        else:
            # Standard execution
            chunking_required = False
            budget_tier = "cheap"
            
        return {
            "workflow": f"{document_class}Pipeline",
            "chunking_required": chunking_required,
            "budget_tier": budget_tier,
            "tools_granted": ["linkedin_lookup"] if document_class == "CompanySite" else []
        }
