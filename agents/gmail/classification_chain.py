# ai_agent/agents/gmail/classification_chain.py

import re
import logging
from abc import ABC, abstractmethod
from typing import Dict, Optional

from .secure_pattern_cache import get_pattern_cache
from .secure_pattern_loader import get_pattern_loader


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


class PatternCacheHandler(EmailHandler):
    """Check pattern cache first (fast path, no LLM)."""
    
    def __init__(self, pattern_cache):
        super().__init__()
        self.pattern_cache = pattern_cache
    
    def _process(self, email_data: Dict) -> Optional[Dict]:
        body = email_data.get("body", "")
        subject = email_data.get("subject", "")
        
        cached = self.pattern_cache.get(body, subject)
        if cached and cached.get("amount", 0) > 0:
            logger.info(f"📚 CACHE HIT: {cached.get('vendor')} ${cached.get('amount')}")
            return {
                "category": cached.get("category", "bank_transaction"),
                "action": cached.get("action", "generate"),
                "vendor": cached.get("vendor", ""),
                "amount": cached.get("amount", 0),
                "date": cached.get("date", ""),
                "card_last4": cached.get("card_last4", "0000"),
                "reason": "cache_hit"
            }
        return None


class TradeConfirmationHandler(EmailHandler):
    """Skip trade confirmations - patterns from encrypted storage."""
    
    def __init__(self):
        super().__init__()
        self.pattern_loader = get_pattern_loader()
        self._config = None
    
    @property
    def config(self):
        if self._config is None:
            self._config = self.pattern_loader.get_patterns("trade_confirmation")
        return self._config
    
    def _process(self, email_data: Dict) -> Optional[Dict]:
        if not self.config:
            return None
            
        body = email_data.get("body", "").lower()
        subject = email_data.get("subject", "").lower()
        combined = f"{subject} {body}"
        
        # Check patterns
        for pattern in self.config.get("patterns", []):
            if re.search(pattern, combined):
                logger.info(f"📊 Trade confirmation detected")
                return {
                    "category": self.config.get("category", "marketing"),
                    "action": self.config.get("action", "read"),
                    "vendor": "",
                    "amount": 0.0,
                    "date": "",
                    "card_last4": "0000",
                    "reason": "trade_confirmation"
                }
        
        # Check phrases
        for phrase in self.config.get("phrases", []):
            if phrase in combined:
                logger.info(f"📊 Trade confirmation detected (phrase)")
                return {
                    "category": self.config.get("category", "marketing"),
                    "action": self.config.get("action", "read"),
                    "vendor": "",
                    "amount": 0.0,
                    "date": "",
                    "card_last4": "0000",
                    "reason": "trade_confirmation_phrase"
                }
        
        return None


class OrderConfirmationHandler(EmailHandler):
    """Skip order confirmations without attachments."""
    
    PATTERNS = [
        r'order\s*[#:]\s*\d+',
        r'confirmation\s*[#:]\s*\d+',
        r'thank you for your order',
    ]
    
    def _process(self, email_data: Dict) -> Optional[Dict]:
        body = email_data.get("body", "").lower()
        subject = email_data.get("subject", "").lower()
        has_attachment = email_data.get("has_attachment", False)
        combined = f"{subject} {body}"
        
        for pattern in self.PATTERNS:
            if re.search(pattern, combined):
                if has_attachment:
                    return {
                        "category": "vendor_receipt",
                        "action": "download",
                        "vendor": "",
                        "amount": 0.0,
                        "date": "",
                        "card_last4": "0000",
                        "reason": "order_with_attachment"
                    }
                else:
                    return {
                        "category": "marketing",
                        "action": "read",
                        "vendor": "",
                        "amount": 0.0,
                        "date": "",
                        "card_last4": "0000",
                        "reason": "order_no_attachment"
                    }
        return None


class MarketingEmailHandler(EmailHandler):
    """Skip marketing/promotional emails."""
    
    PATTERNS = [
        r'unsubscribe',
        r'newsletter',
        r'limited time',
        r'last chance',
        r'enrollment closes',
        r'click here to join',
    ]
    
    def _process(self, email_data: Dict) -> Optional[Dict]:
        body = email_data.get("body", "").lower()
        subject = email_data.get("subject", "").lower()
        combined = f"{subject} {body}"
        
        for pattern in self.PATTERNS:
            if re.search(pattern, combined):
                logger.info(f"📧 Marketing email detected")
                return {
                    "category": "marketing",
                    "action": "read",
                    "vendor": "",
                    "amount": 0.0,
                    "date": "",
                    "card_last4": "0000",
                    "reason": "marketing"
                }
        return None


class LLMFallbackHandler(EmailHandler):
    """Last resort - use LLM and learn from it."""
    
    def __init__(self, llm_client, pattern_cache):
        super().__init__()
        self.llm_client = llm_client
        self.pattern_cache = pattern_cache
    
    def _process(self, email_data: Dict) -> Optional[Dict]:
        from .helpers import extract_transaction_with_llm
        
        logger.info("🤖 Using LLM for classification")
        
        result = extract_transaction_with_llm(
            email_data.get("sender", ""),
            email_data.get("subject", ""),
            email_data.get("body", ""),
            self.llm_client
        )
        
        # Learn from successful extraction
        if result.get("amount", 0) > 0 and result.get("vendor"):
            self.pattern_cache.learn(
                email_data.get("body", ""),
                email_data.get("subject", ""),
                {
                    "vendor": result.get("vendor"),
                    "amount": result.get("amount"),
                    "category": "bank_transaction",
                    "action": "generate",
                    "date": result.get("date", ""),
                    "card_last4": result.get("card_last4", "0000")
                }
            )
            logger.info(f"📚 Learned new pattern: {result.get('vendor')} ${result.get('amount')}")
        
        return {
            "category": "bank_transaction" if result.get("amount", 0) > 0 else "other",
            "action": "generate" if result.get("amount", 0) > 0 else "read",
            "vendor": result.get("vendor", ""),
            "amount": result.get("amount", 0),
            "date": result.get("date", ""),
            "card_last4": result.get("card_last4", "0000"),
            "reason": "llm_fallback"
        }


class ClassificationChain:
    """Main chain builder."""
    
    def __init__(self, llm_client=None):
        self.llm_client = llm_client
        self.pattern_cache = get_pattern_cache()
        self._chain = self._build_chain()
    
    def _build_chain(self):
        pattern_handler = PatternCacheHandler(self.pattern_cache)
        trade_handler = TradeConfirmationHandler()
        order_handler = OrderConfirmationHandler()
        marketing_handler = MarketingEmailHandler()
        llm_handler = LLMFallbackHandler(self.llm_client, self.pattern_cache)
        
        pattern_handler.set_next(trade_handler)\
                     .set_next(order_handler)\
                     .set_next(marketing_handler)\
                     .set_next(llm_handler)
        
        return pattern_handler
    
    def classify(self, email_data: Dict) -> Dict:
        result = self._chain.handle(email_data)
        
        defaults = {
            "category": "other",
            "action": "keep",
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