import re
import json
import logging
from pathlib import Path
from typing import Dict
from cryptography.fernet import Fernet

logger = logging.getLogger(__name__)


class BankPatternLoader:
    """Load encrypted bank regex patterns."""
    
    def __init__(self):
        self.patterns_file = Path(__file__).parent / "credit_card_patterns.enc"
        self.cipher = self._get_cipher()
        self._patterns = None
    
    def _get_cipher(self) -> Fernet:
        from config.settings import get_settings
        settings = get_settings()
        key = settings.encryption_key
        
        if not key:
            raise ValueError("ENCRYPTION_KEY not found in settings")
        
        return Fernet(key.encode())
    
    def _load_patterns(self) -> Dict:
        if not self.patterns_file.exists():
            logger.warning(f"Pattern file not found: {self.patterns_file}")
            return self._get_default_patterns()
        
        try:
            encrypted = self.patterns_file.read_bytes()
            decrypted = self.cipher.decrypt(encrypted)
            patterns = json.loads(decrypted)
            logger.info(f"✅ Loaded bank patterns for {len(patterns)} banks")
            return patterns
        except Exception as e:
            logger.error(f"Failed to load patterns: {e}")
            return self._get_default_patterns()
    
    def _get_default_patterns(self) -> Dict:
        return {
            "rbc": {
                "patterns": [
                    r'([A-Z]{3}\s+\d{1,2})\s+([A-Z]{3}\s+\d{1,2})\s+(.+?)\s+\$([\d,]+\.\d{2})'
                ],
                "currency": "CAD"
            },
            "capital_one": {
                "patterns": [
                    r'(\w{3}\d{1,2})\s+(\w{3}\d{1,2})\s+(.+?)\s+\$([\d,]+\.\d{2})'
                ],
                "currency": "USD"
            },
            "amex": {
                "patterns": [
                    r'(\d{2}/\d{2}/\d{4})\s+(.+?)\s+\$?([\d,]+\.\d{2})'
                ],
                "currency": "CAD"
            },
            "rogers": {
                "patterns": [
                    r'(\d{4}-\d{2}-\d{2})\s+(.+?)\s+([\d,]+\.\d{2})'
                ],
                "currency": "CAD"
            }
        }
    
    def get_patterns(self, bank: str) -> Dict:
        if self._patterns is None:
            self._patterns = self._load_patterns()
        return self._patterns.get(bank, {})
    
    def get_all_patterns(self) -> Dict:
        if self._patterns is None:
            self._patterns = self._load_patterns()
        return self._patterns


_pattern_loader = None


def get_bank_pattern_loader() -> BankPatternLoader:
    global _pattern_loader
    if _pattern_loader is None:
        _pattern_loader = BankPatternLoader()
    return _pattern_loader
