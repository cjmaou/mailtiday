# ai_agent/agents/bank_registry.py
print("🔵 LOADING bank_registry.py - VERSION WITH GENERIC HANDLER")  # Add this

import logging
from typing import Optional, Dict
from .marketing_handler import MarketingHandler, DeadlineReminderHandler

logger = logging.getLogger(__name__)


class BaseBankHandler:
    """Base class for all bank/transaction handlers."""
    
    def __init__(self, bank_name: str):
        self.bank_name = bank_name
    
    def can_handle(self, sender: str, subject: str, body: str) -> bool:
        """Check if this handler can process the email."""
        raise NotImplementedError
    
    def extract_transaction(self, sender: str, subject: str, body: str) -> Optional[Dict]:
        """Extract transaction details. Override in subclass."""
        raise NotImplementedError
    
    def get_bank_code(self) -> str:
        """Return short bank code for filename."""
        raise NotImplementedError


class GenericTransactionHandler(BaseBankHandler):
    """
    Generic handler for ANY transaction email (payment receipts, account credits, etc.)
    Uses LLM for extraction - works with any format.
    """
    
    def __init__(self):
        super().__init__("Generic Transaction")
    
    def can_handle(self, sender: str, subject: str, body: str) -> bool:
        """
        Check if this looks like a transaction email.
        Returns True for ANY email that contains transaction-like patterns.
        This ensures no transaction is missed.
        """
        text = f"{subject} {body}".lower()
        
        # Keywords that indicate a transaction
        transaction_indicators = [
            'payment received', 'payment has been received', 'account payment',
            'your payment', 'payment confirmation', 'receipt', 'invoice',
            'purchase', 'charged', 'total:', 'amount paid', 'transaction',
            'you paid', 'your total', 'order confirmation', 'billing statement'
        ]
        
        # If it has transaction indicators AND isn't clearly marketing, handle it
        has_transaction = any(indicator in text for indicator in transaction_indicators)
        
        # Exclude obvious marketing (but marketing_handler already filters these)
        marketing_excludes = [
            'unsubscribe', 'newsletter', 'weekly digest', 'promotion',
            'sale ends', 'last chance', 'enrollment closes'
        ]
        is_marketing = any(exclude in text for exclude in marketing_excludes)
        
        return has_transaction and not is_marketing
    
    def extract_transaction(self, sender: str, subject: str, body: str) -> Optional[Dict]:
        """
        Extract transaction using LLM.
        This method expects llm_extract to be called instead.
        """
        # This should not be called directly - use llm_extract
        logger.warning("GenericTransactionHandler.extract_transaction called without LLM")
        return None
    
    def llm_extract(self, sender: str, subject: str, body: str, llm_client) -> Optional[Dict]:
        """Extract transaction using LLM."""
        from .gmail.helpers import extract_transaction_with_llm
        return extract_transaction_with_llm(sender, subject, body, llm_client)

    def get_bank_code(self) -> str:
        return "GEN"  # Generic transaction code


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
        """Initialize with all bank handlers."""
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

        # Register Marketing handlers (these return None for transactions)
        try:
            from .marketing_handler import MarketingHandler, NewsletterHandler, PromotionalHandler, DeadlineReminderHandler
            self.register(DeadlineReminderHandler())  # Most specific first
            self.register(PromotionalHandler())
            self.register(NewsletterHandler())
            self.register(MarketingHandler())  # Most general last
            logger.info("Marketing handlers registered")
        except ImportError as e:
            logger.warning(f"Could not load Marketing handlers: {e}")

        # Register Generic Transaction Handler (catches ALL transaction emails)
        # This must be registered LAST so specific bank handlers take priority
        try:
            self.register(GenericTransactionHandler())
            logger.info("Generic Transaction handler registered (LLM-powered)")
        except Exception as e:
            logger.warning(f"Could not load Generic Transaction handler: {e}")

        # After registering all handlers, log them:
        logger.info("=" * 60)
        logger.info("REGISTERED HANDLERS:")
        for h in self._handlers:
            logger.info(f"  - {h.bank_name}")
        logger.info("=" * 60)


        logger.info(f"Bank registry initialized with {len(self._handlers)} handlers")
    
    def register(self, handler):
        """Register a bank handler."""
        self._handlers.append(handler)
        logger.debug(f"Registered bank handler: {handler.bank_name}")
    
    def get_handler(self, sender: str, subject: str, body: str):
        """Find the appropriate handler for an email."""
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
        """List all registered handlers."""
        return [h.bank_name for h in self._handlers]


# Singleton instance
_bank_registry = BankRegistry()


def get_bank_handler(sender: str, subject: str, body: str):
    """Get the appropriate bank handler for an email."""
    return _bank_registry.get_handler(sender, subject, body)


def list_bank_handlers():
    """List all registered bank handlers."""
    return _bank_registry.list_handlers()