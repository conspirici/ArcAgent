from pydantic import BaseModel
from typing import Dict, Any, List

class ValidationPipeline:
    """
    Validates the extracted Pydantic models through multiple decoupled stages.
    Stage 1: Schema Validation (Pydantic inherently handles this)
    Stage 2: Business Logic Validation
    Stage 3: Cross-source Validation (Future)
    """
    
    @staticmethod
    def business_validation(model: BaseModel) -> Dict[str, float]:
        """
        Applies domain-specific rules to determine how 'good' the data is.
        Returns a dictionary of field names mapped to a score between 0.0 and 1.0.
        """
        scores = {}
        data = model.model_dump()
        
        # Rule 1: Company must have a name
        if data.get("company_name"):
            scores["company_name"] = 1.0
        else:
            scores["company_name"] = 0.0
            
        # Rule 2: Emails should look valid
        emails = data.get("emails", [])
        if emails and all("@" in e and "." in e for e in emails):
            scores["email"] = 1.0
        elif emails:
            scores["email"] = 0.5 # Has emails, but format looks strange
        else:
            scores["email"] = 0.0
            
        # Rule 3: Phones should exist
        phones = data.get("phones", [])
        scores["phone"] = 1.0 if phones else 0.0
        
        # Rule 4: Social Links
        socials = data.get("social_links", [])
        scores["social_links"] = 1.0 if socials else 0.0
            
        return scores
