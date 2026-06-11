# ai_agent/agents/gmail/classification_chain.py

import re
import logging
from abc import ABC, abstractmethod
from typing import Dict, Optional

from .structured_pattern_cache import get_structured_cache

logger = logging.getLogger(__name__)


class EmailHandler(ABC):
    """Abstract handler for email classification."""
    
    def __init__(self):
        self._next_handler = None
    
    def set_next(self, handler):
        self._next_handler = handler
        return handler
    
    def handle(self, email_data: Dict) -> Optional[Dict]:
        result = self._process(email_data)
        if result is not None:
            result["handled_by"] = self.__class__.__name__
            return result
        if self._next_handler:
            return self._next_handler.handle(email_data)
        return None
    
    @abstractmethod
    def _process(self, email_data: Dict) -> Optional[Dict]:
        pass


class StructuredPatternHandler(EmailHandler):
    """Match email by STRUCTURE and extract using regex."""
    
    def __init__(self):
        super().__init__()
        self.structured_cache = get_structured_cache()
    
    def _process(self, email_data: Dict) -> Optional[Dict]:
        sender = email_data.get("sender", "")
        subject = email_data.get("subject", "")
        body = email_data.get("body", "")
        
        pattern, extraction = self.structured_cache.get_pattern_with_fallback(sender, subject, body)
        
        if not pattern:
            return None
        
        if extraction.success and extraction.amount > 0:
            logger.info(f"📐 STRUCTURED PATTERN: amount=${extraction.amount}, vendor={extraction.vendor}")
            return {
                "category": "bank_transaction",
                "action": "generate",
                "vendor": extraction.vendor,
                "amount": extraction.amount,
                "date": extraction.date,
                "card_last4": extraction.card_last4,
                "description": f"{extraction.vendor} ${extraction.amount:.2f}",
                "reason": "structured_pattern_hit"
            }
        
        # Pattern matched but no amount found (like marketing emails)
        logger.info(f"📐 STRUCTURED PATTERN (no amount): {pattern.pattern_id}")
        return {
            "category": "marketing",
            "action": "read",
            "vendor": "",
            "amount": 0.0,
            "date": "",
            "card_last4": "0000",
            "description": "",
            "reason": "structured_pattern_no_amount"
        }





class LLMFallbackHandler(EmailHandler):
    """Last resort - use LLM and learn from it."""
    
    def __init__(self, llm_client, structured_cache):
        super().__init__()
        self.llm_client = llm_client
        self.structured_cache = structured_cache
    
    def _process(self, email_data: Dict) -> Optional[Dict]:
        from .helpers import extract_transaction_with_llm
        
        logger.info("🤖 Using LLM for classification")
        
        result = extract_transaction_with_llm(
            email_data.get("sender", ""),
            email_data.get("subject", ""),
            email_data.get("body", ""),
            self.llm_client
        )
        
        # Learn from successful extraction - store as structured pattern
        if result.get("amount", 0) > 0 and result.get("vendor"):
            # Create regex patterns based on where values were found
            body = email_data.get("body", "")
            amount_pattern = self._create_amount_pattern(body, result.get("amount", 0))
            vendor_pattern = self._create_vendor_pattern(body, result.get("vendor", ""))
            
            self.structured_cache.learn_pattern(
                sender=email_data.get("sender", ""),
                subject=email_data.get("subject", ""),
                body=body,
                amount_pattern=amount_pattern,
                vendor_pattern=vendor_pattern
            )
            logger.info(f"📚 Learned new structured pattern: {result.get('vendor')} ${result.get('amount')}")
        
        return {
            "category": "bank_transaction" if result.get("amount", 0) > 0 else "other",
            "action": "generate" if result.get("amount", 0) > 0 else "read",
            "vendor": result.get("vendor", ""),
            "amount": result.get("amount", 0),
            "date": result.get("date", ""),
            "card_last4": result.get("card_last4", "0000"),
            "reason": "llm_fallback"
        }
    
    def _create_amount_pattern(self, body: str, amount: float) -> str:
        """Create regex pattern to find amount in similar emails."""
        amount_str = f"{amount:.2f}"
        if amount_str in body:
            idx = body.find(amount_str)
            context = body[max(0, idx-40):min(len(body), idx+40)]
            if 'Purchase Amount:' in context:
                return r'Purchase Amount:\s*\$?(\d+\.\d{2})'
            elif 'charged' in context:
                return r'charged\s*\$?(\d+\.\d{2})'
            elif 'Total:' in context:
                return r'Total:\s*\$?(\d+\.\d{2})'
        return r'\$\s*(\d+\.\d{2})'
    
    def _create_vendor_pattern(self, body: str, vendor: str) -> str:
        """Create regex pattern to find vendor in similar emails."""
        if vendor and vendor in body:
            idx = body.find(vendor)
            context = body[max(0, idx-50):min(len(body), idx+30)]
            if 'Transaction Description:' in context:
                return r'Transaction Description:\s*(.+?)(?:\n|$)'
            elif 'Merchant:' in context:
                return r'Merchant:\s*(.+?)(?:\n|$)'
            elif 'towards' in context:
                return r'towards\s+(.+?)(?:\.|\n|$)'
        return r''


class ClassificationChain:
    """Main chain builder."""
    
    def __init__(self, llm_client=None):
        self.llm_client = llm_client
        self.structured_cache = get_structured_cache()
        self._chain = self._build_chain()
    
    def _build_chain(self):
        # Structured pattern handler (learns ALL email types)
        structured_handler = StructuredPatternHandler()
        
        # LLM fallback (last resort - also learns)
        llm_handler = LLMFallbackHandler(self.llm_client, self.structured_cache)
        
        # Simple chain
        structured_handler.set_next(llm_handler)
        
        return structured_handler
    
    def classify(self, email_data: Dict) -> Dict:
        result = self._chain.handle(email_data)
        
        defaults = {
            "category": "other",
            "action": "read",
            "vendor": "",
            "amount": 0.0,
            "date": "",
            "card_last4": "0000",
            "reason": "unknown"
        }
        
        final = defaults.copy()
        if result:
            final.update(result)
        
        logger.info(f"🔗 Result: {final['category']}/{final['action']} - {final['reason']}")
        return final


def create_classification_chain(llm_client):
    """Factory function to create the chain."""
    return ClassificationChain(llm_client)