# ai_agent/agents/bank_capital1.py

from .bank_base_handler import BaseBankHandler
import json
import re
import logging
from datetime import datetime
from typing import Optional, Dict

logger = logging.getLogger(__name__)

_EXTRACT_PROMPT = """You are extracting transaction details from a Capital One credit card email.

Email body:
{body}

Capital One emails look like this:
  "your Quicksilver Credit Card ending in 1576 was charged twice for the same amount of $27.54 on Apr. 23, 2026"
  followed by a merchant name on its own line, e.g. "CITY BEER"

Return ONLY a valid JSON object with these exact keys:
{{
  "vendor": "<merchant name, e.g. City Beer>",
  "amount": <numeric amount, e.g. 27.54>,
  "date": "<YYYY-MM-DD>",
  "card_last4": "<4 digits>"
}}

Rules:
- amount: a positive number (no $ sign)
- date: convert "Apr. 23, 2026" → "2026-04-23"
- card_last4: digits after "ending in" or "..."
- vendor: the merchant/store name - this is CRITICAL, look for a line with just the merchant name
- If a field cannot be found, use: vendor="Unknown", amount=0.0, date="", card_last4="0000"
Return ONLY the JSON object, no explanation."""


class CapitalOneHandler(BaseBankHandler):
    """Handler for Capital One credit card emails."""

    def __init__(self):
        super().__init__()
        self.bank_name = "Capital One"
        self.bank_patterns = [
            r'capital\s*one',
            r'capitalone\.com',
            r'quicksilver',
            r'venture\s*card',
            r'savor\s*card',
        ]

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

    def can_handle(self, sender: str, subject: str, body: str) -> bool:
        combined = f"{sender} {subject} {body}".lower()
        for pattern in self.bank_patterns:
            if re.search(pattern, combined, re.IGNORECASE):
                logger.debug(f"CapitalOne pattern matched: {pattern}")
                return True
        return False

    def llm_extract(self, sender: str, subject: str, body: str, llm_client) -> Optional[Dict]:
        """Extract via a targeted LLM prompt. Returns dict on success, None on failure."""
        try:
            prompt = _EXTRACT_PROMPT.format(body=body[:2000])
            response = llm_client.generate(prompt)
            # Strip markdown fences if present
            clean = re.sub(r'```(?:json)?|```', '', response).strip()
            data = json.loads(clean)
            
            # Safe amount extraction
            amount = data.get("amount", 0)
            amount = self._safe_float(amount)
            
            if amount <= 0:
                logger.warning("CapitalOne LLM extract returned amount=0, will fall back to regex")
                return None
            
            result = {
                "vendor": self._safe_str(data.get("vendor", "Unknown"), "Unknown"),
                "amount": amount,
                "date": self._safe_str(data.get("date", "")),
                "card_last4": self._safe_str(data.get("card_last4", "0000"), "0000"),
            }
            logger.info(f"CapitalOne LLM extracted: {result}")
            return result
        except Exception as e:
            logger.warning(f"CapitalOne LLM extract failed ({e}), falling back to regex")
            return None

    def extract_transaction(self, sender: str, subject: str, body: str) -> dict:
        """Regex fallback extraction from Capital One email - CONSISTENT version."""
        result = {
            "vendor": "Unknown",
            "amount": 0.0,
            "date": "",
            "card_last4": "0000",
        }

        if not body:
            return result

        # First, try to find the merchant name - it's usually a line by itself after the amount
        merchant_patterns = [
            r'amount of\s+\$?\d+\.\d{2}.*?\n\s*([A-Z][A-Z\s&\'\-]+?)(?:\n|$)',
            r'(?:at|towards)\s+([A-Z][A-Z\s&\'\-]+?)(?:\.|\n|$)',
            r'\n\s*([A-Z][A-Z\s&\'\-]{3,})\s*\n',
            r'MERCHANT:\s*(.+?)(?:\n|$)',
            r'Transaction Description:\s*(.+?)(?:\n|$)',
        ]
        
        for pattern in merchant_patterns:
            match = re.search(pattern, body, re.IGNORECASE | re.MULTILINE)
            if match:
                vendor_raw = re.sub(r'\s+', ' ', match.group(1).strip())
                vendor_raw = re.sub(r'[^\w\s\&\-]', '', vendor_raw)
                if vendor_raw:
                    if len(vendor_raw) > 2 and vendor_raw.upper() != vendor_raw:
                        result["vendor"] = vendor_raw.title()
                    else:
                        result["vendor"] = vendor_raw
                    logger.debug(f"CapitalOne vendor found: {result['vendor']}")
                    break

        # Amount extraction with safe conversion
        amount_patterns = [
            r'same amount of\s+\$?(\d+\.\d{2})',
            r'amount of\s+\$?(\d+\.\d{2})',
            r'\$(\d+\.\d{2})\s+(?:was|has been|charged)',
            r'charged\s+\$?(\d+\.\d{2})',
            r'(\d+\.\d{2})\s+USD',
            r'Purchase Amount:\s*\$?\s*(\d+\.\d{2})',
        ]
        for pattern in amount_patterns:
            match = re.search(pattern, body, re.IGNORECASE)
            if match:
                result["amount"] = self._safe_float(match.group(1))
                if result["amount"] > 0:
                    logger.debug(f"CapitalOne amount found: ${result['amount']}")
                    break

        # Card last 4 extraction with safe conversion
        card_patterns = [
            r'ending\s+in\s+(\d{4})',
            r'\.\.\.(\d{4})',
            r'\*{4}(\d{4})',
            r'\*{8,}(\d{4})',
            r'card[:\s]+[*\d]*(\d{4})',
        ]
        for pattern in card_patterns:
            match = re.search(pattern, body, re.IGNORECASE)
            if match:
                result["card_last4"] = self._safe_str(match.group(1), "0000")
                if result["card_last4"] and result["card_last4"] != "0000":
                    logger.debug(f"CapitalOne card found: ****{result['card_last4']}")
                    break

        # Date extraction with safe conversion
        date_patterns = [
            r'on\s+(\w+\.?\s+\d{1,2},\s+\d{4})',
            r'(\w+\.?\s+\d{1,2},\s+\d{4})',
            r'Transaction Date:\s*(\w+\s+\d{1,2},\s+\d{4})',
            r'(\d{4}-\d{2}-\d{2})',
        ]
        for pattern in date_patterns:
            match = re.search(pattern, body, re.IGNORECASE)
            if match:
                date_str = re.sub(r'\.\s', ' ', match.group(1).strip()).rstrip('.')
                for fmt in ('%b %d, %Y', '%B %d, %Y', '%Y-%m-%d'):
                    try:
                        dt = datetime.strptime(date_str, fmt)
                        result["date"] = dt.strftime('%Y-%m-%d')
                        break
                    except ValueError:
                        continue
                if result["date"]:
                    logger.debug(f"CapitalOne date found: {result['date']}")
                    break

        # If vendor is still "Unknown" but we have a subject line with merchant info
        if result["vendor"] == "Unknown" and subject:
            subject_match = re.search(r'(?:purchase|charge|transaction)(?:\s+at)?\s+(\w+)', subject, re.IGNORECASE)
            if subject_match:
                result["vendor"] = self._safe_str(subject_match.group(1), "Unknown").title()

        logger.info(
            f"CapitalOne regex extracted: vendor={result['vendor']}, "
            f"amount=${result['amount']}, card=****{result['card_last4']}, date={result['date']}"
        )
        return result

    def get_bank_code(self) -> str:
        return "CAP1"