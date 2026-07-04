# ai_agent/credit_cards/bank_registry.py
print("🔵 LOADING bank_registry.py - VERSION WITH GENERIC HANDLER")

import logging
from typing import Optional, Dict

logger = logging.getLogger(__name__)


class BaseBankHandler:
    """Base class for all bank/transaction handlers."""
    
    def __init__(self, bank_name: str):
        self.bank_name = bank_name
    
    def can_handle(self, sender: str, subject: str, body: str) -> bool:
        raise NotImplementedError
    
    def extract_transaction(self, sender: str, subject: str, body: str) -> Optional[Dict]:
        raise NotImplementedError
    
    def get_bank_code(self) -> str:
        raise NotImplementedError


class GenericTransactionHandler(BaseBankHandler):
    """Generic handler for transaction emails. Uses LLM for extraction."""
    
    def __init__(self):
        super().__init__("Generic Transaction")
    
    def can_handle(self, sender: str, subject: str, body: str) -> bool:
        text = f"{subject} {body}".lower()
        
        transaction_indicators = [
            'payment received', 'payment has been received', 'account payment',
            'your payment', 'payment confirmation', 'receipt', 'invoice',
            'purchase', 'charged', 'total:', 'amount paid', 'transaction',
            'you paid', 'your total', 'order confirmation', 'billing statement'
        ]
        
        has_transaction = any(indicator in text for indicator in transaction_indicators)
        
        marketing_excludes = [
            'unsubscribe', 'newsletter', 'weekly digest', 'promotion',
            'sale ends', 'last chance', 'enrollment closes'
        ]
        is_marketing = any(exclude in text for exclude in marketing_excludes)
        
        return has_transaction and not is_marketing
    
    def extract_transaction(self, sender: str, subject: str, body: str) -> Optional[Dict]:
        logger.warning("GenericTransactionHandler.extract_transaction called without LLM")
        return None
    
    def llm_extract(self, sender: str, subject: str, body: str, llm_client) -> Optional[Dict]:
        from gmail.helpers import extract_transaction_with_llm
        return extract_transaction_with_llm(sender, subject, body, llm_client)

    def get_bank_code(self) -> str:
        return "GEN"


# ✅ REMOVED: DeadlineReminderHandler from email registry
# The DeadlineReminderHandler should ONLY be used for credit card PDF processing,
# NOT for email transaction processing.

class BankRegistry:
    """Registry for bank handlers."""
    
    _instance = None
    _handlers = []
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialize()
        return cls._instance
    
    def _initialize(self):
        self._handlers = []
        
        # Register RBC handler
        try:
            from .bank_rbc import RBCHandler
            self.register(RBCHandler())
            logger.info("RBC handler registered")
        except ImportError as e:
            logger.warning(f"Could not load RBC handler: {e}")
        
        # Register Capital1 handler
        try:
            from .bank_capital1 import CapitalOneHandler
            self.register(CapitalOneHandler())
            logger.info("Capital One handler registered")
        except ImportError as e:
            logger.warning(f"Could not load Capital One handler: {e}")
        
        # ✅ REMOVED: DeadlineReminderHandler (only for PDF processing, not emails)
        # ✅ REMOVED: MarketingHandler (only for PDF processing, not emails)

        # Register Generic Transaction Handler (catches ALL transaction emails)
        self.register(GenericTransactionHandler())
        logger.info("Generic Transaction handler registered (LLM-powered)")

        logger.info("=" * 60)
        logger.info("REGISTERED HANDLERS (EMAIL):")
        for h in self._handlers:
            logger.info(f"  - {h.bank_name}")
        logger.info("=" * 60)
        logger.info(f"Bank registry initialized with {len(self._handlers)} handlers")
    
    def register(self, handler):
        self._handlers.append(handler)
        logger.debug(f"Registered bank handler: {handler.bank_name}")
    
    def get_handler(self, sender: str, subject: str, body: str):
        for handler in self._handlers:
            try:
                if handler.can_handle(sender, subject, body):
                    logger.info(f"Handler found: {handler.bank_name}")
                    return handler
            except Exception as e:
                logger.warning(f"Error checking handler {handler.bank_name}: {e}")
                continue
        return None
    
    def list_handlers(self):
        return [h.bank_name for h in self._handlers]


_bank_registry = BankRegistry()


def get_bank_handler(sender: str, subject: str, body: str):
    return _bank_registry.get_handler(sender, subject, body)


def list_bank_handlers():
    return _bank_registry.list_handlers()