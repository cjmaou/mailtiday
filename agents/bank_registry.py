# ai_agent/agents/bank_registry.py

import logging
from typing import Optional
from .marketing_handler import MarketingHandler, DeadlineReminderHandler



logger = logging.getLogger(__name__)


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
        
        # Future bank handlers - comment out until files exist
        # try:
        #     from .bank_td import TDHandler
        #     self.register(TDHandler())
        # except ImportError:
        #     pass
        # Register Capital1 handler
        try:
            from .bank_capital1 import CapitalOneHandler
            self.register(CapitalOneHandler())
            logger.info("Capital One handler registered")
        except ImportError as e:
            logger.warning(f"Could not load Capital One handler: {e}")

        # Register Marketing handlers
        try:
            from .marketing_handler import MarketingHandler, NewsletterHandler, PromotionalHandler, DeadlineReminderHandler
            self.register(DeadlineReminderHandler())  # Most specific first
            self.register(PromotionalHandler())
            self.register(NewsletterHandler())
            self.register(MarketingHandler())  # Most general last
            logger.info("Marketing handlers registered")
        except ImportError as e:
            logger.warning(f"Could not load Marketing handlers: {e}")



        logger.info(f"Bank registry initialized with {len(self._handlers)} handlers")
    
    def register(self, handler):
        """Register a bank handler."""
        self._handlers.append(handler)
        logger.info(f"Registered bank handler: {handler.bank_name}")
    
    def get_handler(self, sender: str, subject: str, body: str):
        """Find the appropriate handler for an email."""
        for handler in self._handlers:
            if handler.can_handle(sender, subject, body):
                logger.debug(f"Handler found: {handler.bank_name}")
                return handler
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