# ai_agent/agents/gmail/secure_loader.py

import json
import base64
import logging
from pathlib import Path
from typing import Dict, List, Optional
from cryptography.fernet import Fernet

logger = logging.getLogger(__name__)


class SecureLoader:
    """Secure loader for prompts and examples using encryption key from settings."""
    
    def __init__(self):
        self.base_dir = Path(__file__).parent
        self.cipher = self._get_cipher()
        self.tier = self._detect_tier()
        logger.info(f"SecureLoader initialized: tier={self.tier}")
    
    def _get_cipher(self) -> Fernet:
        """Get encryption cipher from settings."""
        try:
            from config.settings import get_settings
            settings = get_settings()
            key = settings.encryption_key
            
            if not key:
                raise ValueError("ENCRYPTION_KEY not found in settings")
            
            return Fernet(key.encode())
        except Exception as e:
            logger.error(f"Failed to get encryption key: {e}")
            raise
    
    def _detect_tier(self) -> str:
        """Detect tier based on license file."""
        if Path("/etc/ai_agent/enterprise.lic").exists():
            return "enterprise"
        if Path.home().joinpath(".ai_agent/pro.license").exists():
            return "pro"
        return "community"
    
    def _get_storage_path(self, base_name: str) -> Path:
        """Get storage path for encrypted file."""
        return self.base_dir / f"{base_name}.enc"
    
    def _load_encrypted_file(self, name: str, default=None):
        """Load and decrypt a file."""
        file_path = self._get_storage_path(name)
        
        if not file_path.exists():
            logger.warning(f"Encrypted file not found: {file_path}")
            return default if default is not None else {}
        
        try:
            encrypted = file_path.read_bytes()
            decrypted = self.cipher.decrypt(encrypted)
            return json.loads(decrypted)
        except Exception as e:
            logger.error(f"Failed to load {name}: {e}")
            return default if default is not None else {}
    
    def _save_encrypted_file(self, name: str, data):
        """Encrypt and save a file."""
        file_path = self._get_storage_path(name)
        
        try:
            encrypted = self.cipher.encrypt(json.dumps(data).encode())
            file_path.write_bytes(encrypted)
            file_path.chmod(0o600)
            logger.debug(f"Saved encrypted file: {file_path}")
        except Exception as e:
            logger.error(f"Failed to save {name}: {e}")
    
    # ========== Prompts ==========
    
    def _get_builtin_prompts(self) -> Dict:
        """Built-in minimal prompts (only used if encrypted file is missing)."""
        return {
            'classification': 'Analyze this email. Return JSON with: category, action, vendor, amount, date, card_last4, description',
            'extraction_retry': 'Extract vendor, amount, date, card_last4, description from this email. Return JSON.'
        }
    
    def load_prompt(self, name: str) -> str:
        """Load a prompt by name."""
        # Try encrypted file first
        encrypted_prompts = self._load_encrypted_file("prompts")
        if encrypted_prompts and name in encrypted_prompts:
            prompt = encrypted_prompts[name]
            if prompt:
                logger.debug(f"Loaded prompt '{name}' from encrypted file ({len(prompt)} chars)")
                return prompt
        
        # Fallback to built-in (for development)
        builtin = self._get_builtin_prompts()
        result = builtin.get(name, "")
        if result:
            logger.warning(f"Using built-in prompt for '{name}' (encrypted file not found)")
        return result
    
    def save_prompts(self, prompts: Dict):
        """Save prompts to encrypted storage."""
        self._save_encrypted_file("prompts", prompts)
        logger.info(f"Saved encrypted prompts")
    
    # ========== Examples ==========
    
    def load_examples(self) -> List[Dict]:
        """Load classification examples from encrypted storage."""
        return self._load_encrypted_file("examples", default=[])
    
    def save_examples(self, examples: List[Dict]):
        """Save classification examples to encrypted storage."""
        self._save_encrypted_file("examples", examples)
        logger.info(f"Saved encrypted examples ({len(examples)} entries)")
    
    def add_example(self, snippet: str, description: str, result: dict):
        """Add a single example to encrypted storage."""
        examples = self.load_examples()
        
        # Avoid duplicates
        if any(e.get("snippet") == snippet for e in examples):
            return
        
        from datetime import datetime
        examples.append({
            "description": description,
            "snippet": snippet,
            "result": result,
            "created": datetime.now().isoformat()
        })
        
        # Keep last 500 examples
        if len(examples) > 500:
            examples = examples[-500:]
        
        self.save_examples(examples)
    
    # ========== Feature Detection ==========
    
    def get_max_accounts(self) -> int:
        return {"community": 1, "pro": 5, "enterprise": 999}.get(self.tier, 1)
    
    def can_share_patterns(self) -> bool:
        return self.tier in ["pro", "enterprise"]
    
    def has_audit_logging(self) -> bool:
        return self.tier == "enterprise"


# Global instance
_secure_loader = None


def get_secure_loader() -> SecureLoader:
    """Get the global secure loader instance."""
    global _secure_loader
    if _secure_loader is None:
        _secure_loader = SecureLoader()
    return _secure_loader


# Convenience functions
def get_prompt(name: str) -> str:
    """Get a protected prompt."""
    return get_secure_loader().load_prompt(name)


def get_examples() -> List[Dict]:
    """Get protected classification examples."""
    return get_secure_loader().load_examples()


def save_examples(examples: List[Dict]):
    """Save protected classification examples."""
    get_secure_loader().save_examples(examples)


def add_example(snippet: str, description: str, result: dict):
    """Add a new example to secure storage."""
    get_secure_loader().add_example(snippet, description, result)


def get_tier() -> str:
    """Get current deployment tier."""
    return get_secure_loader().tier