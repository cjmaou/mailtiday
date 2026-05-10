from abc import ABC, abstractmethod
from src.core.llm_client import LocalLLMClient

class BaseModule(ABC):
    """Base class for all agent modules"""
    
    def __init__(self, llm_client: LocalLLMClient):
        self.llm = llm_client
    
    @abstractmethod
    def process(self) -> dict:
        """Process module task and return results"""
        pass
    
    @abstractmethod
    def name(self) -> str:
        """Return module name"""
        pass

