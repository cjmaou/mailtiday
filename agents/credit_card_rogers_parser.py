# ai_agent/agents/credit_card_rogers_parser.py
import re
import logging
from typing import List

from .credit_card_base_parser import BaseParser
from .credit_card_models import Transaction
from .credit_card_utils import extract_merchant

logger = logging.getLogger(__name__)


class RogersParser(BaseParser):
    """Parser for Rogers MasterCard PDF statements"""
    
    def get_bank_name(self) -> str:
        return "Rogers"
    
    def get_currency(self) -> str:
        return "CAD"
    
    def parse(self, content: str, filename: str) -> List[Transaction]:
        transactions = []
        pattern = r'(\d{4}-\d{2}-\d{2})\s+(.+?)\s+([\d,]+\.\d{2})'
        matches = re.findall(pattern, content)
        
        for match in matches:
            date_str, desc, amount_str = match
            amount = float(amount_str.replace(',', ''))
            
            transactions.append(Transaction(
                date=date_str,
                bank=self.get_bank_name(),
                merchant=extract_merchant(desc),
                category='other',
                amount=abs(amount),
                currency=self.get_currency(),
                original_description=desc.strip(),
                is_credit=amount < 0,
            ))
        
        logger.info(f"Rogers: parsed {len(transactions)} transactions from {filename}")
        return transactions