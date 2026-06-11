# ai_agent/agents/gmail/structured_pattern_cache.py

"""
Email structure-based pattern cache.
Matches emails by their format/structure, not exact content.
This is a NEW file that works alongside existing cache.
"""

import json
import re
import hashlib
import logging
from pathlib import Path
from datetime import datetime
from typing import Dict, Optional, List, Any, Tuple
from dataclasses import dataclass, asdict
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
import base64
import platform
import uuid

logger = logging.getLogger(__name__)


@dataclass
class EmailPattern:
    """Represents an email structure pattern."""
    pattern_id: str
    sender_domain: str
    indicators: List[str]
    amount_pattern: str
    vendor_pattern: str
    date_pattern: str
    card_pattern: str
    confidence: int
    created: str
    last_used: str
    uses: int


class ExtractionResult:
    """Result of extraction with success/failure status."""
    
    def __init__(self):
        self.success = False
        self.amount = 0.0
        self.vendor = ""
        self.date = ""
        self.card_last4 = "0000"
        self.errors = []
        self.warnings = []
    
    def to_dict(self) -> Dict:
        return {
            "amount": self.amount,
            "vendor": self.vendor,
            "date": self.date,
            "card_last4": self.card_last4,
            "success": self.success,
            "errors": self.errors,
            "warnings": self.warnings
        }
    
    @classmethod
    def from_dict(cls, data: Dict) -> 'ExtractionResult':
        result = cls()
        result.amount = data.get("amount", 0.0)
        result.vendor = data.get("vendor", "")
        result.date = data.get("date", "")
        result.card_last4 = data.get("card_last4", "0000")
        result.success = data.get("success", False)
        result.errors = data.get("errors", [])
        result.warnings = data.get("warnings", [])
        return result


class StructuredPatternCache:
    """
    Cache that matches emails by their STRUCTURE, not exact content.
    Works like: "RBC purchase alert email" (any amount), not specific email.
    """
    
    def __init__(self):
        self.cache_file = Path(__file__).parent / "structured_patterns.enc"
        self.machine_id = self._get_machine_id()
        self.cipher = self._get_cipher()
        self.patterns: List[EmailPattern] = []
        self._load()
    
    def _get_machine_id(self) -> str:
        identifiers = [
            platform.node(),
            str(uuid.getnode()),
            platform.machine(),
        ]
        try:
            with open('/etc/machine-id', 'r') as f:
                identifiers.append(f.read().strip())
        except:
            pass
        combined = '|'.join(identifiers)
        return hashlib.sha256(combined.encode()).hexdigest()[:32]
    
    def _get_cipher(self) -> Fernet:
        salt = b'ai_agent_permanent_salt_v2'
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=100000,
        )
        key = base64.urlsafe_b64encode(kdf.derive(self.machine_id.encode()))
        return Fernet(key)
    
    def _extract_sender_domain(self, sender: str) -> str:
        """Extract domain from email sender."""
        match = re.search(r'@([a-zA-Z0-9\-\.]+)', sender)
        if match:
            domain = match.group(1).lower()
            # Remove common subdomains
            domain = re.sub(r'^(alerts|notifications|noreply|info)\.', '', domain)
            return domain
        return sender.lower()
    
    def _extract_indicators(self, body: str, subject: str) -> List[str]:
        """Extract structural indicators from email."""
        indicators = []
        
        # Label patterns (high-value indicators)
        label_patterns = [
            'Purchase Amount:',
            'Transaction Description:',
            'Transaction Date:',
            'Merchant:',
            'towards',
            'Card ending in',
            'Total:',
            'Amount:',
            'Date:',
            'Order #',
            'Invoice #',
        ]
        
        for label in label_patterns:
            if label in body or label in subject:
                indicators.append(label)
        
        # Structural patterns
        if 'share' in body.lower() or 'stock' in body.lower():
            indicators.append('STOCK_TRADE')
        
        if 'unsubscribe' in body.lower():
            indicators.append('HAS_UNSUBSCRIBE')
        
        if re.search(r'\$\s*\d+\.\d{2}', body):
            indicators.append('HAS_DOLLAR_AMOUNT')
        
        return indicators
    
    def _create_pattern_id(self, sender_domain: str, indicators: List[str]) -> str:
        """Create a unique pattern ID from structure."""
        content = f"{sender_domain}|{'|'.join(sorted(indicators))}"
        return hashlib.md5(content.encode()).hexdigest()[:16]
    
    def get_pattern(self, sender: str, subject: str, body: str) -> Optional[EmailPattern]:
        """Find pattern matching this email's structure."""
        sender_domain = self._extract_sender_domain(sender)
        indicators = self._extract_indicators(body, subject)
        pattern_id = self._create_pattern_id(sender_domain, indicators)
        
        for pattern in self.patterns:
            if pattern.pattern_id == pattern_id:
                pattern.last_used = datetime.now().isoformat()
                pattern.uses += 1
                self._save()
                logger.debug(f"📐 Pattern match: {pattern_id} (uses: {pattern.uses})")
                return pattern
        
        return None
    
    def learn_pattern(self, sender: str, subject: str, body: str, 
                      amount_pattern: str, vendor_pattern: str,
                      date_pattern: str = "", card_pattern: str = "") -> EmailPattern:
        """Learn a new email structure pattern."""
        sender_domain = self._extract_sender_domain(sender)
        indicators = self._extract_indicators(body, subject)
        pattern_id = self._create_pattern_id(sender_domain, indicators)
        
        # Check if already exists
        for existing in self.patterns:
            if existing.pattern_id == pattern_id:
                existing.confidence += 1
                self._save()
                return existing
        
        # Create new pattern
        pattern = EmailPattern(
            pattern_id=pattern_id,
            sender_domain=sender_domain,
            indicators=indicators,
            amount_pattern=amount_pattern,
            vendor_pattern=vendor_pattern,
            date_pattern=date_pattern,
            card_pattern=card_pattern,
            confidence=1,
            created=datetime.now().isoformat(),
            last_used=datetime.now().isoformat(),
            uses=1
        )
        
        self.patterns.append(pattern)
        self._save()
        logger.info(f"📐 Learned new pattern: {pattern_id} ({', '.join(indicators[:3])}...)")
        return pattern
    
    def extract_from_pattern(self, pattern: EmailPattern, body: str) -> ExtractionResult:
        """
        Extract data from email using pattern regex.
        Returns ExtractionResult with success flag and any errors.
        """
        result = ExtractionResult()
        
        if not pattern:
            result.errors.append("No pattern provided")
            return result
        
        extracted_fields = []
        missing_fields = []
        
        # 1. Extract amount (REQUIRED)
        if pattern.amount_pattern:
            try:
                match = re.search(pattern.amount_pattern, body, re.IGNORECASE | re.MULTILINE)
                if match:
                    try:
                        amount_str = match.group(1)
                        amount_str = re.sub(r'[^\d\.\-]', '', amount_str)
                        if amount_str:
                            result.amount = float(amount_str)
                            extracted_fields.append("amount")
                            logger.debug(f"Extracted amount: ${result.amount}")
                        else:
                            missing_fields.append("amount (empty match)")
                    except (ValueError, TypeError) as e:
                        result.errors.append(f"Failed to convert amount to float: {e}")
                        missing_fields.append("amount (conversion failed)")
                else:
                    missing_fields.append("amount (pattern not matched)")
            except re.error as e:
                result.errors.append(f"Invalid amount regex pattern: {e}")
                missing_fields.append("amount (regex error)")
        else:
            missing_fields.append("amount (no pattern defined)")
        
        # 2. Extract vendor (OPTIONAL)
        if pattern.vendor_pattern:
            try:
                match = re.search(pattern.vendor_pattern, body, re.IGNORECASE | re.MULTILINE)
                if match:
                    vendor = match.group(1).strip()
                    vendor = re.sub(r'^WWW\s+', '', vendor, flags=re.IGNORECASE)
                    vendor = re.sub(r'^HTTP(S)?://', '', vendor, flags=re.IGNORECASE)
                    if vendor:
                        result.vendor = vendor
                        extracted_fields.append("vendor")
                        logger.debug(f"Extracted vendor: {result.vendor}")
                    else:
                        result.warnings.append("Vendor pattern matched but returned empty value")
                else:
                    result.warnings.append("Vendor pattern not matched")
            except re.error as e:
                result.warnings.append(f"Invalid vendor regex pattern: {e}")
        else:
            result.warnings.append("No vendor pattern defined")
        
        # 3. Extract date (OPTIONAL)
        if pattern.date_pattern:
            try:
                match = re.search(pattern.date_pattern, body, re.IGNORECASE | re.MULTILINE)
                if match:
                    result.date = match.group(1).strip()
                    extracted_fields.append("date")
                    logger.debug(f"Extracted date: {result.date}")
            except re.error as e:
                result.warnings.append(f"Invalid date regex pattern: {e}")
        
        # 4. Extract card_last4 (OPTIONAL)
        if pattern.card_pattern:
            try:
                match = re.search(pattern.card_pattern, body, re.IGNORECASE | re.MULTILINE)
                if match:
                    result.card_last4 = match.group(1).strip()
                    extracted_fields.append("card_last4")
                    logger.debug(f"Extracted card: ****{result.card_last4}")
            except re.error as e:
                result.warnings.append(f"Invalid card regex pattern: {e}")
        
        # Determine success
        if result.amount > 0:
            result.success = True
            logger.info(f"✅ Pattern extraction successful: amount=${result.amount}, vendor={result.vendor}")
        else:
            result.success = False
            result.errors.append(f"Amount extraction failed: {missing_fields}")
            logger.warning(f"❌ Pattern extraction failed: {missing_fields}")
        
        return result
    
    def extract_from_pattern_safe(self, pattern: EmailPattern, body: str) -> Dict:
        """Safe extraction that never raises exceptions."""
        try:
            result = self.extract_from_pattern(pattern, body)
            return result.to_dict()
        except Exception as e:
            logger.error(f"Unexpected error in pattern extraction: {e}")
            return {
                "amount": 0.0,
                "vendor": "",
                "date": "",
                "card_last4": "0000",
                "success": False,
                "errors": [f"Unexpected error: {str(e)}"],
                "warnings": []
            }
    
    def get_pattern_with_fallback(self, sender: str, subject: str, body: str) -> Tuple[Optional[EmailPattern], ExtractionResult]:
        """Get pattern and attempt extraction."""
        pattern = self.get_pattern(sender, subject, body)
        if not pattern:
            return None, ExtractionResult()
        extraction_result = self.extract_from_pattern(pattern, body)
        return pattern, extraction_result
    
    def _load(self):
        """Load patterns from encrypted file."""
        if not self.cache_file.exists():
            return
        
        try:
            encrypted = self.cache_file.read_bytes()
            decrypted = self.cipher.decrypt(encrypted)
            data = json.loads(decrypted)
            self.patterns = [EmailPattern(**p) for p in data.get("patterns", [])]
            logger.info(f"📐 Loaded {len(self.patterns)} structured patterns")
        except Exception as e:
            logger.warning(f"Failed to load structured patterns: {e}")
    
    def _save(self):
        """Save patterns to encrypted file."""
        try:
            data = {
                "version": "2.0",
                "machine_id": self.machine_id,
                "updated": datetime.now().isoformat(),
                "patterns": [asdict(p) for p in self.patterns]
            }
            encrypted = self.cipher.encrypt(json.dumps(data).encode())
            self.cache_file.write_bytes(encrypted)
            self.cache_file.chmod(0o600)
        except Exception as e:
            logger.warning(f"Failed to save structured patterns: {e}")
    
    def get_stats(self) -> Dict:
        """Get cache statistics."""
        return {
            "total_patterns": len(self.patterns),
            "patterns": [{
                "pattern_id": p.pattern_id,
                "sender_domain": p.sender_domain,
                "confidence": p.confidence,
                "uses": p.uses
            } for p in self.patterns]
        }


# Global instance
_structured_cache = None


def get_structured_cache() -> StructuredPatternCache:
    """Get global structured cache instance."""
    global _structured_cache
    if _structured_cache is None:
        _structured_cache = StructuredPatternCache()
    return _structured_cache