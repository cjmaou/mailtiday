# ai_agent/agents/structured_bank_cache.py

import re
import json
import hashlib
import logging
import base64
import platform
import uuid
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass, asdict
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

logger = logging.getLogger(__name__)


@dataclass
class BankPattern:
    """Represents a bank PDF structure pattern."""
    pattern_id: str
    bank_name: str
    indicators: List[str]
    date_pattern: str
    merchant_pattern: str
    amount_pattern: str
    sample_transaction: Dict
    confidence: int
    created: str
    last_used: str
    uses: int


class StructuredBankCache:
    """Self-learning cache for bank PDF patterns."""
    
    def __init__(self):
        self.cache_file = Path(__file__).parent / "structured_bank_cache.enc"
        self.machine_id = self._get_machine_id()
        self.cipher = self._get_cipher()
        self.patterns: List[BankPattern] = []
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
        from config.settings import get_settings
        settings = get_settings()
        key = settings.encryption_key
        
        if not key:
            raise ValueError("ENCRYPTION_KEY not found in settings")
        
        return Fernet(key.encode())
    
    def _extract_indicators(self, content: str) -> List[str]:
        """Extract structural indicators from PDF content."""
        indicators = []
        
        # Bank-specific indicators
        if 'RBC' in content or 'ROYAL BANK' in content:
            indicators.append('RBC')
        if 'CAPITAL ONE' in content or 'CAPITALONE' in content:
            indicators.append('CAPITAL_ONE')
        if 'AMERICAN EXPRESS' in content or 'AMEX' in content:
            indicators.append('AMEX')
        if 'ROGERS' in content:
            indicators.append('ROGERS')
        
        # Structural indicators
        if 'Transaction Date' in content:
            indicators.append('HAS_TRANSACTION_DATE')
        if 'Posting Date' in content:
            indicators.append('HAS_POSTING_DATE')
        if 'MERCHANT' in content:
            indicators.append('HAS_MERCHANT_LABEL')
        if 'Amount' in content:
            indicators.append('HAS_AMOUNT_LABEL')
        
        # Table structure indicators
        if re.search(r'[A-Z]{3}\s+\d{1,2}', content):
            indicators.append('DATE_FORMAT_MMM_DD')
        if re.search(r'\d{2}/\d{2}/\d{4}', content):
            indicators.append('DATE_FORMAT_MM_DD_YYYY')
        if re.search(r'\$\d+\.\d{2}', content):
            indicators.append('HAS_DOLLAR_AMOUNT')
        
        return indicators
    
    def _create_pattern_id(self, bank_name: str, indicators: List[str]) -> str:
        content = f"{bank_name}|{'|'.join(sorted(indicators))}"
        return hashlib.md5(content.encode()).hexdigest()[:16]
    
    def get_pattern(self, content: str, filename: str) -> Optional[Dict]:
        """Find pattern matching this PDF."""
        indicators = self._extract_indicators(content)
        bank_name = self._detect_bank(content, filename)
        pattern_id = self._create_pattern_id(bank_name, indicators)
        
        for pattern in self.patterns:
            if pattern.pattern_id == pattern_id:
                pattern.last_used = datetime.now().isoformat()
                pattern.uses += 1
                self._save()
                logger.debug(f"📐 Bank pattern match: {pattern_id}")
                return {
                    "transactions": [pattern.sample_transaction],
                    "bank": bank_name
                }
        
        return None
    
    def _detect_bank(self, content: str, filename: str) -> str:
        content_lower = content.lower()
        
        if 'rbc' in content_lower or 'royal bank' in content_lower:
            return 'rbc'
        if 'capital one' in content_lower or 'capitalone' in content_lower:
            return 'capital_one'
        if 'american express' in content_lower or 'amex' in content_lower:
            return 'amex'
        if 'rogers' in content_lower:
            return 'rogers'
        
        return 'unknown'
    
    def learn_pattern(self, content: str, filename: str, transactions: List, bank: str):
        """Learn a new pattern from successful LLM extraction."""
        if not transactions:
            return
        
        indicators = self._extract_indicators(content)
        pattern_id = self._create_pattern_id(bank, indicators)
        
        # Check if already exists
        for existing in self.patterns:
            if existing.pattern_id == pattern_id:
                existing.confidence += 1
                existing.sample_transaction = asdict(transactions[0]) if transactions else {}
                self._save()
                logger.info(f"📚 Updated existing pattern for {bank} (confidence: {existing.confidence})")
                return
        
        # Create new pattern
        sample_tx = transactions[0] if transactions else {}
        new_pattern = BankPattern(
            pattern_id=pattern_id,
            bank_name=bank,
            indicators=indicators,
            date_pattern=self._infer_date_pattern(content, sample_tx),
            merchant_pattern=self._infer_merchant_pattern(content, sample_tx),
            amount_pattern=self._infer_amount_pattern(content, sample_tx),
            sample_transaction=asdict(sample_tx) if sample_tx else {},
            confidence=1,
            created=datetime.now().isoformat(),
            last_used=datetime.now().isoformat(),
            uses=1
        )
        
        self.patterns.append(new_pattern)
        self._save()
        logger.info(f"📚 Learned new bank pattern: {bank} - {pattern_id}")
        
        # Also update regex patterns file
        self._update_regex_patterns(bank, transactions, content)
    
    def _infer_date_pattern(self, content: str, transaction) -> str:
        """Infer date pattern from content."""
        if transaction and hasattr(transaction, 'date') and transaction.date:
            date_str = transaction.date
            if re.search(r'\d{4}-\d{2}-\d{2}', date_str):
                return r'(\d{4}-\d{2}-\d{2})'
            if re.search(r'\d{2}/\d{2}/\d{4}', date_str):
                return r'(\d{2}/\d{2}/\d{4})'
        
        # Look for common patterns
        if re.search(r'[A-Z]{3}\s+\d{1,2}', content):
            return r'([A-Z]{3}\s+\d{1,2})'
        if re.search(r'\d{2}/\d{2}/\d{4}', content):
            return r'(\d{2}/\d{2}/\d{4})'
        
        return r'(\d{4}-\d{2}-\d{2})'
    
    def _infer_merchant_pattern(self, content: str, transaction) -> str:
        """Infer merchant pattern from content."""
        if transaction and hasattr(transaction, 'merchant') and transaction.merchant:
            merchant = transaction.merchant
            # Find merchant in content
            idx = content.find(merchant)
            if idx != -1:
                context = content[max(0, idx-50):min(len(content), idx+len(merchant)+50)]
                if re.search(r'[A-Z][A-Z\s]+', context):
                    return r'([A-Z][A-Z\s]+)'
        
        return r'([A-Z][A-Z\s]+)'
    
    def _infer_amount_pattern(self, content: str, transaction) -> str:
        """Infer amount pattern from content."""
        if transaction and hasattr(transaction, 'amount') and transaction.amount:
            amount_str = f"{transaction.amount:.2f}"
            return rf'\$?{re.escape(amount_str)}'
        
        return r'\$?(\d+\.\d{2})'
    
    def _update_regex_patterns(self, bank: str, transactions: List, content: str):
        """Update credit_card_patterns.enc with new regex pattern."""
        try:
            from cryptography.fernet import Fernet
            from config.settings import get_settings
            
            settings = get_settings()
            cipher = Fernet(settings.encryption_key.encode())
            
            patterns_file = Path(__file__).parent / "credit_card_patterns.enc"
            
            # Load existing patterns
            if patterns_file.exists():
                encrypted = patterns_file.read_bytes()
                all_patterns = json.loads(cipher.decrypt(encrypted))
            else:
                all_patterns = {}
            
            # Create new regex pattern from sample transaction
            sample = transactions[0] if transactions else None
            if not sample:
                return
            
            merchant = sample.merchant if hasattr(sample, 'merchant') else sample.get('merchant', '')
            amount = sample.amount if hasattr(sample, 'amount') else sample.get('amount', 0)
            
            # Find merchant in content
            idx = content.find(merchant)
            if idx == -1:
                return
            
            # Get context and infer pattern structure
            context = content[max(0, idx-100):min(len(content), idx+len(merchant)+100)]
            
            # Detect date format
            date_match = re.search(r'([A-Z]{3}\s+\d{1,2})', context)
            if date_match:
                pattern = rf"{date_match.group(1)}.*?{re.escape(merchant)}.*?\${amount:.2f}"
            else:
                date_match = re.search(r'(\d{2}/\d{2}/\d{4})', context)
                if date_match:
                    pattern = rf"{date_match.group(1)}.*?{re.escape(merchant)}.*?\${amount:.2f}"
                else:
                    pattern = rf".*?{re.escape(merchant)}.*?\${amount:.2f}"
            
            # Add to patterns
            if bank not in all_patterns:
                all_patterns[bank] = {"patterns": [], "currency": "CAD"}
            
            if pattern not in all_patterns[bank]["patterns"]:
                all_patterns[bank]["patterns"].insert(0, pattern)
                # Keep only last 10 patterns
                all_patterns[bank]["patterns"] = all_patterns[bank]["patterns"][:10]
                
                # Save back
                encrypted = cipher.encrypt(json.dumps(all_patterns).encode())
                patterns_file.write_bytes(encrypted)
                logger.info(f"📚 Added new regex pattern for {bank}")
                
        except Exception as e:
            logger.warning(f"Failed to update regex patterns: {e}")
    
    def _load(self):
        """Load patterns from encrypted file."""
        if not self.cache_file.exists():
            return
        
        try:
            encrypted = self.cache_file.read_bytes()
            decrypted = self.cipher.decrypt(encrypted)
            data = json.loads(decrypted)
            self.patterns = [BankPattern(**p) for p in data.get("patterns", [])]
            logger.info(f"📐 Loaded {len(self.patterns)} bank patterns")
        except Exception as e:
            logger.warning(f"Failed to load bank patterns: {e}")
    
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
            logger.warning(f"Failed to save bank patterns: {e}")
    
    def get_stats(self) -> Dict:
        """Get cache statistics."""
        return {
            "total_patterns": len(self.patterns),
            "by_bank": {}
        }
    
    def clear(self):
        """Clear all patterns."""
        self.patterns = []
        self._save()
        logger.info("Cleared all bank patterns")


_structured_bank_cache = None


def get_structured_bank_cache() -> StructuredBankCache:
    global _structured_bank_cache
    if _structured_bank_cache is None:
        _structured_bank_cache = StructuredBankCache()
    return _structured_bank_cache