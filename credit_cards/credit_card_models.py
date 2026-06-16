# ai_agent/agents/credit_card_models.py
from dataclasses import dataclass
from typing import Dict, List

@dataclass
class Transaction:
    date: str
    bank: str
    merchant: str
    category: str
    amount: float
    currency: str
    original_description: str
    is_credit: bool = False

@dataclass
class MonthlySummary:
    bank: str
    currency: str
    total_charges: float
    total_credits: float
    net_spent: float
    transaction_count: int
    top_category: str
    top_merchant: str
    categories: Dict[str, float]