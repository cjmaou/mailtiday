# credit_cards/__init__.py
"""
Credit card package.

Layout
------
credit_cards/
  credit_card_agent.py      — orchestrator (CreditCardAgent)
  credit_card_base_parser.py — abstract BaseParser
  credit_card_chain.py      — Chain of Responsibility pattern matcher
  credit_card_models.py     — Transaction dataclass
  credit_card_snapshot.py   — deduplication / snapshot
  credit_card_summary.py    — reporting & Telegram formatter
  credit_card_utils.py      — categorisation helpers
  credit_card_validator.py  — validation logic
  bank_base_handler.py      — abstract BaseBankHandler
  bank_registry.py          — handler registry + get_bank_handler()
  bank_rbc.py               — RBC handler
  bank_capital1.py          — Capital One handler
  bank_pattern_loader.py    — encrypted pattern loader
  marketing_handler.py      — MarketingHandler, DeadlineReminderHandler
  secure_bank_loader.py     — encrypted bank prompt loader
  structured_bank_cache.py  — structured pattern cache

Moved from agents/
  agents/credit_card_*.py   → credit_cards/credit_card_*.py  (unchanged)
  agents/bank_*.py          → credit_cards/bank_*.py          (unchanged)
  agents/marketing_handler.py     → credit_cards/marketing_handler.py
  agents/secure_bank_loader.py    → credit_cards/secure_bank_loader.py
  agents/structured_bank_cache.py → credit_cards/structured_bank_cache.py
"""

from .credit_card_agent import CreditCardAgent
from .credit_card_models import Transaction
from .credit_card_summary import CreditCardSummary
from .bank_registry import get_bank_handler

__all__ = [
    "CreditCardAgent",
    "Transaction",
    "CreditCardSummary",
    "get_bank_handler",
]
