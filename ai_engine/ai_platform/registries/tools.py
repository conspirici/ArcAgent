from typing import Callable, Dict, List

class ToolRegistry:
    """
    Dependency Injection container for equipping capabilities with specific actions.
    Prevents hardcoding tool initialization inside reasoning pipelines.
    """
    _tools: Dict[str, Callable] = {}
    
    @classmethod
    def register(cls, name: str, tool_func: Callable):
        cls._tools[name] = tool_func
        
    @classmethod
    def get(cls, name: str) -> Callable:
        if name not in cls._tools:
            raise KeyError(f"Tool '{name}' not found in registry.")
        return cls._tools[name]
        
    @classmethod
    def get_all(cls, names: List[str]) -> List[Callable]:
        return [cls.get(n) for n in names]

# Example dummy tool registrations
def dummy_linkedin_lookup(company_name: str) -> str:
    return f"LinkedIn profile for {company_name}"

ToolRegistry.register("linkedin_lookup", dummy_linkedin_lookup)
