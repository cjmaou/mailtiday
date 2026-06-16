# ai_agent/agents/credit_card_base_parser.py
from abc import ABC, abstractmethod
from typing import List
from .credit_card_models import Transaction

class BaseParser(ABC):
    """Base class for bank-specific PDF parsers"""
    
    @abstractmethod
    def parse(self, content: str, filename: str) -> List[Transaction]:
        """Parse PDF content and return list of transactions"""
        pass
    
    @abstractmethod
    def get_bank_name(self) -> str:
        """Return bank display name"""
        pass
    
    @abstractmethod
    def get_currency(self) -> str:
        """Return currency (CAD or USD)"""
        pass