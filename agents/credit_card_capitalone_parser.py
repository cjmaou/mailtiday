# ai_agent/agents/credit_card_capitalone_parser.py
import re
import logging
from datetime import datetime
from typing import List

from .credit_card_base_parser import BaseParser
from .credit_card_models import Transaction
from .credit_card_utils import extract_merchant

logger = logging.getLogger(__name__)


class CapitalOneParser(BaseParser):
    """Parser for Capital One PDF statements (USD)"""
    
    def get_bank_name(self) -> str:
        return "Capital One"
    
    def get_currency(self) -> str:
        return "USD"
    
    def parse(self, content: str, filename: str) -> List[Transaction]:
        transactions = []
        
        # Look for the exact transaction pattern from the debug output
        # Pattern: "Apr18 Apr18 E-Z*PASSNYREBILLSTATENISLANDNY $25.00"
        
        lines = content.split('\n')
        
        # Find the transaction table - look for "CHANGJIANGMAO#1576:Transactions"
        in_transaction_section = False
        transaction_lines = []
        
        for i, line in enumerate(lines):
            line = line.strip()
            
            # Start capturing after "CHANGJIANGMAO#1576:Transactions"
            if 'CHANGJIANGMAO#1576:Transactions' in line or 'CHANGJIANG MAO #1576:Transactions' in line:
                in_transaction_section = True
                continue
            
            # Also start after "TransDate PostDate Description Amount"
            if in_transaction_section and 'TransDate' in line and 'PostDate' in line:
                continue  # Skip header line
            
            if in_transaction_section:
                # Stop when we hit summary or another section
                if 'Total Transactions' in line or 'ZHIQINGJIAN' in line or 'Fees' in line:
                    break
                
                # Collect transaction lines (they have dates and $)
                if line and '$' in line and len(line) > 10:
                    transaction_lines.append(line)
        
        # Parse each transaction line
        for line in transaction_lines:
            # Pattern: "Apr18 Apr18 E-Z*PASSNYREBILLSTATENISLANDNY $25.00"
            # Split by spaces
            parts = line.split()
            
            if len(parts) < 4:
                continue
            
            # First two parts are dates
            date_str1 = parts[0]  # Apr18
            date_str2 = parts[1]  # Apr18
            
            # Last part is amount with $
            amount_part = parts[-1]
            if not amount_part.startswith('$'):
                continue
            
            amount_str = amount_part[1:].replace(',', '')
            amount = float(amount_str)
            
            # Merchant is everything between dates and amount
            merchant = ' '.join(parts[2:-1])
            
            # Convert date "Apr18" to "Apr 18"
            clean_date = re.sub(r'([A-Za-z]{3})(\d{1,2})', r'\1 \2', date_str1)
            trans_date = self._convert_date(clean_date)
            
            # Clean merchant name
            clean_merchant = self._clean_merchant(merchant)
            
            if clean_merchant and len(clean_merchant) > 2 and amount < 500:
                transactions.append(Transaction(
                    date=trans_date,
                    bank=self.get_bank_name(),
                    merchant=clean_merchant,
                    category='other',
                    amount=amount,
                    currency=self.get_currency(),
                    original_description=line,
                    is_credit=False,
                ))
        
        logger.info(f"Capital One: parsed {len(transactions)} transactions from {filename}")
        return transactions
    
    def _clean_merchant(self, text: str) -> str:
        if not text:
            return "Unknown"
        
        # Remove state abbreviations at the end
        text = re.sub(r'\s+(NY|NJ|CA|TX|FL|IL|WA|MA|PA|VA|CO|GA|NC|MI|OH)$', '', text)
        # Remove common suffixes
        text = re.sub(r'\s+(INC|LLC|LTD|CORP|CO)$', '', text, flags=re.IGNORECASE)
        # Remove special characters
        text = re.sub(r'[^\w\s]', ' ', text)
        # Remove extra spaces
        text = ' '.join(text.split())
        
        return text[:40] if text else "Unknown"
    
    def _convert_date(self, date_str: str) -> str:
        """Convert date format like 'Apr 18' to YYYY-MM-DD"""
        month_map = {
            'JAN': 1, 'FEB': 2, 'MAR': 3, 'APR': 4, 'MAY': 5, 'JUN': 6,
            'JUL': 7, 'AUG': 8, 'SEP': 9, 'OCT': 10, 'NOV': 11, 'DEC': 12
        }
        
        parts = date_str.strip().split()
        if len(parts) >= 2:
            month_str = parts[0][:3].upper()
            try:
                day = int(parts[1])
                month = month_map.get(month_str, 1)
                year = datetime.now().year
                # If month is Jan and current month is Dec, statement is from next year
                if month == 1 and datetime.now().month == 12:
                    year = datetime.now().year + 1
                return f"{year}-{month:02d}-{day:02d}"
            except (ValueError, IndexError):
                pass
        
        return datetime.now().strftime("%Y-%m-%d")