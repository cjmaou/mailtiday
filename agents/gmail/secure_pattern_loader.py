import logging
import json
import base64
import hashlib
import platform
import uuid
from pathlib import Path
from typing import Dict
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

logger = logging.getLogger(__name__)


class SecurePatternLoader:
    """Load classification patterns from encrypted storage."""
    
    def __init__(self):
        self.base_dir = Path(__file__).parent
        self.machine_id = self._get_machine_id()
        self.cipher = self._get_cipher()
        self._patterns = None
        logger.info(f"SecurePatternLoader initialized")
    
    def _get_machine_id(self) -> str:
        """Get unique machine identifier for binding."""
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
        combined = "|".join(identifiers)
        return hashlib.sha256(combined.encode()).hexdigest()[:32]
    
    def _get_cipher(self) -> Fernet:
        """Derive encryption key from machine ID."""
        # IMPORTANT: Use SAME salt as secure_loader.py
        salt = b'ai_agent_permanent_salt_v2'  # ← Changed to match secure_loader.py
        
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=100000,  # ← Changed to match secure_loader.py
        )
        key = base64.urlsafe_b64encode(kdf.derive(self.machine_id.encode()))
        return Fernet(key)
    
    def _load_patterns(self) -> Dict:
        """Load and decrypt patterns from file."""
        pattern_file = self.base_dir / "classification_patterns.enc"
        
        if not pattern_file.exists():
            logger.warning(f"Pattern file not found: {pattern_file}")
            return {}
        
        try:
            encrypted = pattern_file.read_bytes()
            decrypted = self.cipher.decrypt(encrypted)
            patterns = json.loads(decrypted)
            logger.info(f"✅ Loaded {len(patterns)} pattern categories")
            return patterns
        except Exception as e:
            logger.error(f"Failed to load patterns: {e}")
            return {}
    
    def get_patterns(self, handler_name: str) -> Dict:
        """Get patterns for a specific handler."""
        if self._patterns is None:
            self._patterns = self._load_patterns()
        return self._patterns.get(handler_name, {})
    
    def get_all_patterns(self) -> Dict:
        """Get all patterns."""
        if self._patterns is None:
            self._patterns = self._load_patterns()
        return self._patterns


_pattern_loader = None


def get_pattern_loader() -> SecurePatternLoader:
    """Get the global pattern loader instance."""
    global _pattern_loader
    if _pattern_loader is None:
        _pattern_loader = SecurePatternLoader()
    return _pattern_loader
