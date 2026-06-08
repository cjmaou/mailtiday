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
    
    def _safe_float(self, value, default=0.0) -> float:
        """Safely convert value to float."""
        if value is None:
            return default
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            # Remove $, commas, and clean
            cleaned = value.replace('$', '').replace(',', '').strip()
            if cleaned == '' or cleaned == 'null':
                return default
            try:
                return float(cleaned)
            except ValueError:
                return default
        return default
    
    def _safe_str(self, value, default="") -> str:
        """Safely convert value to string."""
        if value is None:
            return default
        if isinstance(value, str):
            return value.strip()
        return str(value)
    
    def extract_transaction(self, sender: str, subject: str, body: str) -> dict:
        """Extract transaction details from RBC email."""
        result = {
            "vendor": "",
            "amount": 0.0,
            "date": "",
            "card_last4": "0000"
        }
        
        if not body:
            return result
        
        # ========== EXTRACT AMOUNT ==========
        amount_patterns = [
            r'\$\s*(\d+\.\d{2})',
            r'purchase of [\$]?\s*(\d+\.\d{2})',
            r'charged [\$]?\s*(\d+\.\d{2})',
            r'amount:\s*[\$]?\s*(\d+\.\d{2})',
            r'Purchase Amount:\s*[\$]?\s*(\d+\.\d{2})',
        ]
        for pattern in amount_patterns:
            match = re.search(pattern, body, re.IGNORECASE)
            if match:
                result["amount"] = self._safe_float(match.group(1))
                if result["amount"] > 0:
                    logger.debug(f"RBC amount found: ${result['amount']}")
                    break
        
        # ========== EXTRACT VENDOR ==========
        vendor_patterns = [
            (r'towards\s+(.+?)(?:\.|\n|$)', re.IGNORECASE),
            (r'Transaction Description:\s*(.+?)(?:\n|$)', re.IGNORECASE),
            (r'Merchant:\s*(.+?)(?:\n|$)', re.IGNORECASE),
            (r'at\s+([A-Za-z][^.\n]+?)(?:\.|$)', re.IGNORECASE),
            (r'SQ \*([^\n]+)', re.IGNORECASE),
        ]
        for pattern, flags in vendor_patterns:
            match = re.search(pattern, body, flags)
            if match:
                vendor_raw = match.group(1).strip()
                vendor_raw = re.sub(r'\s+', ' ', vendor_raw)
                # Clean up common prefixes
                if vendor_raw.startswith('WWW '):
                    vendor_raw = vendor_raw[4:]
                result["vendor"] = vendor_raw.title() if vendor_raw else ""
                if result["vendor"]:
                    logger.debug(f"RBC vendor found: {result['vendor']}")
                    break
        
        # ========== EXTRACT DATE ==========
        date_patterns = [
            (r'Transaction Date:\s*(\w+\s+\d{1,2},\s+\d{4})', re.IGNORECASE),
            (r'Date:\s*(\w+\s+\d{1,2},\s+\d{4})', re.IGNORECASE),
            (r'(\d{4}-\d{2}-\d{2})', re.IGNORECASE),
            (r'(\w+\s+\d{1,2},\s+\d{4})', re.IGNORECASE),
        ]
        for pattern, flags in date_patterns:
            match = re.search(pattern, body, flags)
            if match:
                date_str = match.group(1)
                try:
                    # Try different date formats
                    for fmt in ['%B %d, %Y', '%b %d, %Y', '%Y-%m-%d']:
                        try:
                            dt = datetime.strptime(date_str, fmt)
                            result["date"] = dt.strftime('%Y-%m-%d')
                            break
                        except ValueError:
                            continue
                except Exception:
                    result["date"] = date_str[:10] if len(date_str) >= 10 else ""
                
                if result["date"]:
                    logger.debug(f"RBC date found: {result['date']}")
                    break
        
        # ========== EXTRACT CARD LAST 4 ==========
        card_patterns = [
            r'\*{8,}(\d{4})',
            r'card\s+\*{4,}(\d{4})',
            r'account\s+\*{4,}(\d{4})',
            r'ending in\s+(\d{4})',
            r'\.\.\.(\d{4})',
        ]
        for pattern in card_patterns:
            match = re.search(pattern, body, re.IGNORECASE)
            if match:
                result["card_last4"] = self._safe_str(match.group(1), "0000")
                logger.debug(f"RBC card found: ****{result['card_last4']}")
                break
        
        logger.info(f"RBC extracted: vendor={result['vendor']}, amount=${result['amount']}, card=****{result['card_last4']}")
        return result
    
    def llm_extract(self, sender: str, subject: str, body: str, llm_client) -> Optional[Dict]:
        """Extract transaction using LLM (preferred)."""
        from .gmail.helpers import extract_transaction_with_llm
        result = extract_transaction_with_llm(sender, subject, body, llm_client)
        
        # Ensure safe values
        if result:
            result["amount"] = self._safe_float(result.get("amount"))
            result["vendor"] = self._safe_str(result.get("vendor"))
            result["date"] = self._safe_str(result.get("date"))
            result["card_last4"] = self._safe_str(result.get("card_last4"), "0000")
        
        return result
    
    def get_bank_code(self) -> str:
        """Return bank code for RBC."""
        return "RBC"