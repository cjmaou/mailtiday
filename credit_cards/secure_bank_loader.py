import re
import json
import logging
from pathlib import Path
from cryptography.fernet import Fernet

logger = logging.getLogger(__name__)


class SecureBankLoader:
    """Load encrypted bank prompts."""
    
    def __init__(self):
        self.prompts_file = Path(__file__).parent / "bank_prompt.enc"
        self.cipher = self._get_cipher()
        self._prompts = None
    
    def _get_cipher(self) -> Fernet:
        from config.settings import get_settings
        settings = get_settings()
        key = settings.encryption_key
        
        if not key:
            raise ValueError("ENCRYPTION_KEY not found in settings")
        
        return Fernet(key.encode())
    
    def _load_prompts(self) -> dict:
        if not self.prompts_file.exists():
            logger.warning(f"Bank prompt file not found: {self.prompts_file}")
            return self._get_default_prompts()
        
        try:
            encrypted = self.prompts_file.read_bytes()
            decrypted = self.cipher.decrypt(encrypted)
            prompts = json.loads(decrypted)
            logger.info("✅ Loaded bank prompts")
            return prompts
        except Exception as e:
            logger.error(f"Failed to load bank prompts: {e}")
            return self._get_default_prompts()
    
    def _get_default_prompts(self) -> dict:
        return {
            "extraction": """Extract credit card transactions from this PDF content.

Filename: {filename}
Content: {content}

Return JSON with transactions array:
{{
  "transactions": [
    {{
      "date": "YYYY-MM-DD",
      "merchant": "Store Name",
      "amount": 27.54,
      "currency": "CAD",
      "is_credit": false,
      "description": "Original description"
    }}
  ]
}}

Return ONLY valid JSON."""
        }
    
    def get_prompt(self, name: str) -> str:
        if self._prompts is None:
            self._prompts = self._load_prompts()
        return self._prompts.get(name, "")


_secure_bank_loader = None


def get_secure_bank_loader() -> SecureBankLoader:
    global _secure_bank_loader
    if _secure_bank_loader is None:
        _secure_bank_loader = SecureBankLoader()
    return _secure_bank_loader


def get_bank_prompt(name: str) -> str:
    return get_secure_bank_loader().get_prompt(name)
