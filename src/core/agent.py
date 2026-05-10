from typing import List, Dict
from src.core.llm_client import LocalLLMClient
from src.modules.base_module import BaseModule
from src.modules.email_processor import EmailProcessor
from src.modules.notes_processor import NotesProcessor
from src.modules.expense_tracker import ExpenseTracker
from src.utils.logger import get_logger

logger = get_logger(__name__)

class AIAgent:
    def __init__(self):
        self.llm = LocalLLMClient()
        self.modules: List[BaseModule] = []
        self._register_modules()
    
    def _register_modules(self):
        """Register all available modules"""
        self.modules = [
            EmailProcessor(self.llm),
            NotesProcessor(self.llm),
            ExpenseTracker(self.llm)
        ]
    
    def run_module(self, module_name: str) -> Dict:
        """Run a specific module"""
        for module in self.modules:
            if module.name().lower() == module_name.lower():
                logger.info(f"Running module: {module.name()}")
                result = module.process()
                logger.info(f"Result: {result}")
                return result
        return {"success": False, "error": f"Module {module_name} not found"}
    
    def run_all(self) -> Dict[str, Dict]:
        """Run all modules"""
        results = {}
        for module in self.modules:
            try:
                results[module.name()] = module.process()
            except Exception as e:
                results[module.name()] = {"success": False, "error": str(e)}
        return results
    
    def list_modules(self) -> List[str]:
        """List available modules"""
        return [module.name() for module in self.modules]

