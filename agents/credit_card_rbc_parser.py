# ai_agent/agents/credit_card_rbc_parser.py
import re
import logging
from datetime import datetime
from typing import List

from .credit_card_base_parser import BaseParser
from .credit_card_models import Transaction
from .credit_card_utils import extract_merchant

logger = logging.getLogger(__name__)


class RBCParser(BaseParser):
    """Parser for RBC PDF statements"""
    
    def get_bank_name(self) -> str:
        return "RBC"
    
    def get_currency(self) -> str:
        return "CAD"
    
    def parse(self, content: str, filename: str) -> List[Transaction]:
        transactions = []
        
        # Pattern with spaces "APR 14 APR 17 Merchant $40.00"
        pattern1 = r'([A-Z]{3}\s+\d{1,2})\s+([A-Z]{3}\s+\d{1,2})\s+(.+?)\s+\$([\d,]+\.\d{2})'
        matches = re.findall(pattern1, content)
        
        for match in matches:
            trans_date_str, posting_date_str, merchant, amount_str = match
            trans_date = self._convert_date(trans_date_str)
            amount = float(amount_str.replace(',', ''))
            
            transactions.append(Transaction(
                date=trans_date,
                bank=self.get_bank_name(),
                merchant=extract_merchant(merchant),
                category='other',
                amount=abs(amount),
                currency=self.get_currency(),
                original_description=f"{trans_date_str} {posting_date_str} {merchant}",
                is_credit=amount < 0,
            ))
        
        # Pattern without spaces "APR 14APR 17 Merchant$40.00"
        if not transactions:
            pattern2 = r'([A-Z]{3}\s+\d{1,2})([A-Z]{3}\s+\d{1,2})\s+(.+?)\$([\d,]+\.\d{2})'
            matches = re.findall(pattern2, content)
            
            for match in matches:
                trans_date_str, posting_date_str, merchant, amount_str = match
                trans_date = self._convert_date(trans_date_str)
                amount = float(amount_str.replace(',', ''))
                
                transactions.append(Transaction(
                    date=trans_date,
                    bank=self.get_bank_name(),
                    merchant=extract_merchant(merchant),
                    category='other',
                    amount=abs(amount),
                    currency=self.get_currency(),
                    original_description=f"{trans_date_str} {posting_date_str} {merchant}",
                    is_credit=amount < 0,
                ))
        
        logger.info(f"RBC: parsed {len(transactions)} transactions from {filename}")
        return transactions
    
    def _convert_date(self, date_str: str) -> str:
        month_map = {
            'JAN': 1, 'FEB': 2, 'MAR': 3, 'APR': 4, 'MAY': 5, 'JUN': 6,
            'JUL': 7, 'AUG': 8, 'SEP': 9, 'OCT': 10, 'NOV': 11, 'DEC': 12
        }
        
        parts = date_str.strip().split()
        if len(parts) >= 2:
            month_str = parts[0].upper()
            try:
                day = int(parts[1])
                month = month_map.get(month_str, 1)
                year = datetime.now().year
                if month == 1 and datetime.now().month == 12:
                    year = datetime.now().year + 1
                return f"{year}-{month:02d}-{day:02d}"
            except (ValueError, IndexError):
                pass
        
        return datetime.now().strftime("%Y-%m-%d")