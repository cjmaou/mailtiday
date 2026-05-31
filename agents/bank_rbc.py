# ai_agent/agents/bank_rbc.py

from .bank_base_handler import BaseBankHandler
import re
import logging
from datetime import datetime
from typing import Optional, Dict

logger = logging.getLogger(__name__)


class RBCHandler(BaseBankHandler):
    """Handler for RBC Royal Bank emails."""
    
    def __init__(self):
        super().__init__()
        self.bank_name = "RBC"
        self.bank_patterns = [
            r'RBC Royal Bank',
            r'RBC',
            r'rbc\.com',
            r'royalbank\.com'
        ]
    
    def can_handle(self, sender: str, subject: str, body: str) -> bool:
        """Check if this is an RBC email."""
        combined = f"{sender} {subject} {body}".lower()
        for pattern in self.bank_patterns:
            if re.search(pattern.lower(), combined):
                logger.debug(f"RBC pattern matched: {pattern}")
                return True
        return False
    
    def extract_transaction(self, sender: str, subject: str, body: str) -> dict:
        """Extract transaction details from RBC email."""
        result = {
            "vendor": "",
            "amount": 0.0,
            "date": "",
            "card_last4": "0000"
        }
        
        # Extract amount
        amount_patterns = [
            r'\$\s*(\d+\.\d{2})',
            r'purchase of [\$]?\s*(\d+\.\d{2})',
            r'charged [\$]?\s*(\d+\.\d{2})',
            r'amount: [\$]?\s*(\d+\.\d{2})',
        ]
        for pattern in amount_patterns:
            match = re.search(pattern, body, re.IGNORECASE)
            if match:
                result["amount"] = float(match.group(1))
                logger.debug(f"RBC amount found: ${result['amount']}")
                break
        
        # Extract vendor
        vendor_patterns = [
            r'towards\s+(.+?)(?:\.|$)',
            r'at\s+([A-Za-z][^.\n]+?)(?:\.|$)',
            r'merchant:\s*(.+?)(?:\n|$)',
        ]
        for pattern in vendor_patterns:
            match = re.search(pattern, body, re.IGNORECASE)
            if match:
                vendor_raw = match.group(1).strip()
                vendor_raw = re.sub(r'\s+', ' ', vendor_raw)
                result["vendor"] = vendor_raw.title()
                logger.debug(f"RBC vendor found: {result['vendor']}")
                break
        
        # Extract date
        date_patterns = [
            r'Date:\s*(\d{4}-\d{2}-\d{2})',
            r'Transaction Date:\s*(\w+\s+\d{1,2},\s+\d{4})',
            r'(\d{4}-\d{2}-\d{2})',
        ]
        for pattern in date_patterns:
            match = re.search(pattern, body, re.IGNORECASE)
            if match:
                date_str = match.group(1)
                try:
                    if ',' in date_str:
                        result["date"] = datetime.strptime(date_str, '%B %d, %Y').strftime('%Y-%m-%d')
                    else:
                        result["date"] = date_str[:10]
                except:
                    result["date"] = date_str[:10]
                logger.debug(f"RBC date found: {result['date']}")
                break
        
        # Extract card last 4 digits
        card_patterns = [
            r'\*{4,}(\d{4})',
            r'card\s+\*{4,}(\d{4})',
            r'account\s+\*{4,}(\d{4})',
        ]
        for pattern in card_patterns:
            match = re.search(pattern, body, re.IGNORECASE)
            if match:
                result["card_last4"] = match.group(1)
                logger.debug(f"RBC card found: ****{result['card_last4']}")
                break
        
        logger.info(f"RBC extracted: vendor={result['vendor']}, amount=${result['amount']}, card=****{result['card_last4']}")
        return result
    # In bank_rbc.py, bank_capital1.py, etc. - add this method:

    def llm_extract(self, sender: str, subject: str, body: str, llm_client) -> Optional[Dict]:
        """Extract transaction using LLM (preferred)."""
        from .gmail.helpers import extract_transaction_with_llm
        return extract_transaction_with_llm(sender, subject, body, llm_client)