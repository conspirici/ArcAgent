from typing import Dict, Any, Callable

class WorkflowRegistry:
    """
    Maps Document Classes (e.g., CompanySite, PDF) to specific LangGraph pipelines.
    The Pipeline Executor queries this registry to determine which workflow to load.
    """
    _workflows: Dict[str, Callable] = {}
    
    @classmethod
    def register(cls, name: str, graph_factory: Callable):
        cls._workflows[name] = graph_factory
        
    @classmethod
    def get_workflow(cls, name: str) -> Callable:
        if name not in cls._workflows:
            raise KeyError(f"Workflow '{name}' not found in registry.")
        return cls._workflows[name]
