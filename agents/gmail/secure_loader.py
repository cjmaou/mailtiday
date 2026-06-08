# ai_agent/agents/gmail/secure_loader.py

import json
import base64
import logging
import hashlib
import platform
import uuid
from pathlib import Path
from typing import Optional, Dict, List
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

logger = logging.getLogger(__name__)


class SecureLoader:
    """
    Secure loader for ALL data:
    - Prompts (prompts.enc)
    - Classification examples (examples.enc)
    - Patterns (classification_patterns.enc)
    """
    
    def __init__(self):
        self.base_dir = Path(__file__).parent
        self.machine_id = self._get_machine_id()
        self.cipher = self._get_cipher()
        self.tier = self._detect_tier()
        logger.info(f"SecureLoader initialized: tier={self.tier}")
    
    def _get_machine_id(self) -> str:
        """Get unique machine identifier."""
        identifiers = [
            platform.node(),
            str(uuid.getnode()),
            platform.machine(),
        ]
        try:
            with open('/etc/machine-id', 'r') as f:
                identifiers.append(f.read().strip())
            logger.debug("Added machine-id from /etc/machine-id")
        except:
            pass
        combined = "|".join(identifiers)
        return hashlib.sha256(combined.encode()).hexdigest()[:32]
    
    def _get_cipher(self) -> Fernet:
        """Derive encryption key from machine ID."""
        salt = b'ai_agent_permanent_salt_v2'
        
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=100000,
        )
        key = base64.urlsafe_b64encode(kdf.derive(self.machine_id.encode()))
        return Fernet(key)
    
    def _detect_tier(self) -> str:
        """Detect tier based on license file."""
        if Path("/etc/ai_agent/enterprise.lic").exists():
            return "enterprise"
        if Path.home().joinpath(".ai_agent/pro.license").exists():
            return "pro"
        return "community"
    
    # ========== PROMPTS ==========
    
    def load_prompt(self, name: str) -> str:
        """Load a prompt by name."""
        prompts = self._load_encrypted_file("prompts")
        return prompts.get(name, "")
    
    def save_prompts(self, prompts: Dict):
        """Save prompts to encrypted storage."""
        self._save_encrypted_file("prompts", prompts)
    
    # ========== EXAMPLES (classification_examples.json) ==========
    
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
        
        examples.append({
            "description": description,
            "snippet": snippet,
            "result": result,
            "created": str(datetime.now())
        })
        
        # Keep last 500 examples
        if len(examples) > 500:
            examples = examples[-500:]
        
        self.save_examples(examples)
    
    # ========== PATTERNS ==========
    
    def load_patterns(self) -> Dict:
        """Load classification patterns from encrypted storage."""
        return self._load_encrypted_file("classification_patterns", default={})
    
    # ========== INTERNAL METHODS ==========
    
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
    
    # ========== BUILT-IN FALLBACKS ==========
    
    def _get_builtin_prompts(self) -> Dict:
        """Fallback built-in prompts."""
        return {
            'classification': "Analyze this email. Return JSON with: category, vendor, amount, date, card_last4",
            'extraction_retry': "Extract vendor and amount from this email. Return JSON."
        }
    
    # ========== FEATURE DETECTION ==========
    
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
    return get_secure_loader().load_prompt(name)


def get_examples() -> List[Dict]:
    return get_secure_loader().load_examples()


def save_examples(examples: List[Dict]):
    get_secure_loader().save_examples(examples)


def add_example(snippet: str, description: str, result: dict):
    get_secure_loader().add_example(snippet, description, result)


def get_patterns() -> Dict:
    return get_secure_loader().load_patterns()


def get_tier() -> str:
    return get_secure_loader().tier