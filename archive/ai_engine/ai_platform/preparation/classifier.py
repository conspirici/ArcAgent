from typing import Dict, Any

class DocumentClassifier:
    """
    Analyzes normalized artifacts to determine the appropriate reasoning pipeline.
    Prevents running a Company Extraction pipeline on a Privacy Policy or Blog Post.
    """
    
    @staticmethod
    def classify(normalized_data: Dict[str, Any]) -> str:
        # MVP: Heuristic classification.
        # Future: Use a cheap embedding classifier or lightweight LLM call.
        title = normalized_data.get("title", "").lower()
        url = normalized_data.get("canonical_url", "").lower()
        
        if "privacy policy" in title or "terms of service" in title:
            return "LegalDocument"
            
        if "blog" in url or "article" in url:
            return "BlogArticle"
            
        if url.endswith(".pdf"):
            return "PDFDocument"
            
        # Default fallback
        return "CompanySite"
