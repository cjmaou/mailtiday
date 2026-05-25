# ai_agent/agents/bank_base_handler.py

from abc import ABC, abstractmethod
from typing import Dict, Any, Optional
import re
import logging

logger = logging.getLogger(__name__)


class BaseBankHandler(ABC):
    """Base class for all bank handlers."""
    
    def __init__(self):
        self.bank_name = None
        self.bank_patterns = []
    
    @abstractmethod
    def can_handle(self, sender: str, subject: str, body: str) -> bool:
        """Check if this handler can process the email."""
        pass
    
    @abstractmethod
    def extract_transaction(self, sender: str, subject: str, body: str) -> Optional[Dict[str, Any]]:
        """
        Extract transaction details from email.
        Returns dict with: vendor, amount, date, card_last4
        """
        pass
    
    def get_bank_code(self) -> str:
        """Return bank code for filename."""
        return self.bank_name or "BANK"
    def llm_extract(self, sender: str, subject: str, body: str, llm_client) -> dict | None:
        """
        Optional LLM-based extraction. Override in subclasses that need it.
        Return a dict with vendor/amount/date/card_last4 on success, or None to
        fall through to extract_transaction() regex logic.
        """
        return None