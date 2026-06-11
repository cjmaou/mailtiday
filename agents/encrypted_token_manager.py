# /home/john/myrepo/ai_agent/agents/encrypted_token_manager.py

import json
import base64
import logging
from pathlib import Path
from typing import Optional, Dict
from cryptography.fernet import Fernet
from config.settings import get_settings

logger = logging.getLogger(__name__)


class EncryptedTokenManager:
    """Encrypt and store Gmail tokens using the master encryption key."""
    
    def __init__(self):
        settings = get_settings()
        key = settings.encryption_key
        if not key:
            raise ValueError("ENCRYPTION_KEY not set in .env")
        self.cipher = Fernet(key.encode())
        self.token_dir = Path.home() / ".ai_agent" / "tokens"
        self.token_dir.mkdir(parents=True, exist_ok=True)
        logger.info(f"Token manager initialized: {self.token_dir}")
    
    def save_token(self, email: str, token_data: dict) -> bool:
        """Save encrypted token for an email account."""
        try:
            encrypted = self.cipher.encrypt(json.dumps(token_data).encode())
            token_file = self.token_dir / f"{email}.enc"
            token_file.write_bytes(encrypted)
            token_file.chmod(0o600)
            logger.info(f"✅ Saved encrypted token for {email}")
            return True
        except Exception as e:
            logger.error(f"Failed to save token for {email}: {e}")
            return False
    
    def get_token(self, email: str) -> Optional[Dict]:
        """Retrieve and decrypt token for an email account."""
        token_file = self.token_dir / f"{email}.enc"
        if not token_file.exists():
            logger.debug(f"No token found for {email}")
            return None
        
        try:
            encrypted = token_file.read_bytes()
            decrypted = self.cipher.decrypt(encrypted)
            return json.loads(decrypted)
        except Exception as e:
            logger.error(f"Failed to decrypt token for {email}: {e}")
            return None
    
    def delete_token(self, email: str) -> bool:
        """Delete encrypted token for an email account."""
        token_file = self.token_dir / f"{email}.enc"
        if token_file.exists():
            token_file.unlink()
            logger.info(f"✅ Deleted token for {email}")
            return True
        return False
    
    def has_token(self, email: str) -> bool:
        """Check if token exists for an email account."""
        token_file = self.token_dir / f"{email}.enc"
        return token_file.exists()


# Global instance
_token_manager = None


def get_token_manager() -> EncryptedTokenManager:
    global _token_manager
    if _token_manager is None:
        _token_manager = EncryptedTokenManager()
    return _token_manager


def save_gmail_token(email: str, token_data: dict) -> bool:
    return get_token_manager().save_token(email, token_data)


def get_gmail_token(email: str) -> Optional[Dict]:
    return get_token_manager().get_token(email)


def delete_gmail_token(email: str) -> bool:
    return get_token_manager().delete_token(email)