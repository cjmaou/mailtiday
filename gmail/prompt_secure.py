# ai_agent/gmail/prompt_secure.py
"""
Secure, encrypted prompt storage with IP protection.
"""

import os
import json
import hashlib
import base64
import logging
import zlib
import platform
import uuid  # ✅ Keep this at the top
from pathlib import Path
from datetime import datetime
from typing import Dict, Optional, List, Any
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)


class PromptSecure:
    def __init__(self):
        prompt_cache_path = os.getenv('GMAIL_PROMPT_CACHE')
        
        if prompt_cache_path:
            # ✅ Expand ~ to home directory
            self.cache_file = Path(prompt_cache_path).expanduser()
        else:
            # Default fallback
            home = Path.home()
            self.cache_file = home / ".ai_agent" / "gmail_prompt.enc"
        
        # Ensure parent directory exists
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        
        self.machine_id = self._get_machine_id()
        self.cipher = self._get_cipher()
        self._prompt_data: Dict[str, Any] = {}
        self._load()
    
    def _get_machine_id(self) -> str:
        """Get unique machine identifier."""
        identifiers = [
            platform.node(),
            str(uuid.getnode()),  # ✅ Use imported uuid (no local shadowing)
            platform.machine(),
            platform.processor(),
        ]
        
        try:
            machine_id = Path("/etc/machine-id").read_text().strip()
            identifiers.append(machine_id)
        except:
            pass
        
        try:
            import subprocess
            result = subprocess.run(['vol', 'C:'], capture_output=True, text=True)
            identifiers.append(result.stdout)
        except:
            pass
        
        try:
            # ✅ Use the imported uuid (don't re-import)
            mac = ':'.join(['{:02x}'.format((uuid.getnode() >> i) & 0xff) for i in range(0, 48, 8)])
            identifiers.append(mac)
        except:
            pass
        
        combined = "|".join(identifiers)
        return hashlib.sha256(combined.encode()).hexdigest()[:32]
    
    def _get_cipher(self) -> Fernet:
        """Get encryption cipher with machine binding."""
        salt = b'prompt_cache_salt_v3'
        
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=100000,
        )
        
        key = base64.urlsafe_b64encode(kdf.derive(self.machine_id.encode()))
        return Fernet(key)
    
    def _encrypt_data(self, data: Dict) -> bytes:
        """Encrypt data before saving."""
        json_str = json.dumps(data, indent=2)
        compressed = zlib.compress(json_str.encode())
        encrypted = self.cipher.encrypt(compressed)
        return encrypted
    
    def _decrypt_data(self, encrypted: bytes) -> Dict:
        """Decrypt data."""
        decrypted = self.cipher.decrypt(encrypted)
        decompressed = zlib.decompress(decrypted)
        return json.loads(decompressed.decode())
    
    def _load(self):
        """Load and decrypt prompt cache."""
        logger.info(f"📂 Loading prompt from: {self.cache_file}")
        
        if not self.cache_file.exists():
            logger.info("No prompt cache found, using defaults")
            self._load_default_prompts()
            return
        
        try:
            encrypted = self.cache_file.read_bytes()
            data = self._decrypt_data(encrypted)
            
            if data.get("machine_id") != self.machine_id:
                logger.warning("Prompt cache from different machine - using defaults")
                self._load_default_prompts()
                return
            
            self._prompt_data = data.get("prompts", {})
            logger.info(f"📚 Loaded encrypted prompts from {self.cache_file} (version {data.get('version', 'unknown')})")
            
        except Exception as e:
            logger.warning(f"Failed to load prompt cache: {e}")
            self._load_default_prompts()
    
    def _save(self):
        """Encrypt and save prompt cache."""
        try:
            data = {
                "version": "3.0",
                "machine_id": self.machine_id,
                "updated": datetime.now().isoformat(),
                "prompts": self._prompt_data
            }
            
            encrypted = self._encrypt_data(data)
            self.cache_file.write_bytes(encrypted)
            
            try:
                self.cache_file.chmod(0o600)
            except:
                pass
            
            logger.info(f"💾 Prompt saved to {self.cache_file}")
            
        except Exception as e:
            logger.warning(f"Failed to save prompt cache: {e}")
    
    def _load_default_prompts(self):
        """Load default prompts (fallback)."""
        from .prompt_loader import get_default_prompt
        self._prompt_data = {
            "system_prompt": get_default_prompt(),
            "version": "3.0",
            "last_updated": datetime.now().isoformat()
        }
        logger.info("Using default prompts as fallback")
    
    def _save_examples(self, examples_data: Dict):
        """Save examples to the cache."""
        self._prompt_data["examples"] = examples_data
        self._save()
    
    def load_prompts(self, prompt_data: Dict):
        """Load new prompts into cache."""
        self._prompt_data = prompt_data
        self._save()
        logger.info(f"✅ Prompts loaded into {self.cache_file}")
    
    def get_prompt(self) -> Optional[str]:
        """Get the system prompt."""
        return self._prompt_data.get("system_prompt")
    
    def get_examples(self) -> Optional[List]:
        """Get the examples."""
        examples = self._prompt_data.get("examples", {})
        return examples.get("examples", [])
    
    def get_version(self) -> str:
        """Get prompt version."""
        return self._prompt_data.get("version", "unknown")
    
    def get_last_updated(self) -> str:
        """Get last updated timestamp."""
        return self._prompt_data.get("last_updated", "unknown")
    
    def get_stats(self) -> Dict:
        """Get cache statistics."""
        return {
            "version": self.get_version(),
            "last_updated": self.get_last_updated(),
            "prompt_length": len(self.get_prompt() or ""),
            "examples_count": len(self.get_examples() or []),
            "cache_file": str(self.cache_file),
            "machine_id": self.machine_id[:8] + "..."
        }
    
    def clear(self):
        """Clear the cache (for testing)."""
        if self.cache_file.exists():
            self.cache_file.unlink()
        self._prompt_data = {}
        self._load_default_prompts()
        logger.info("Prompt cache cleared")


# Global instance
_prompt_cache = None


def get_prompt_cache() -> PromptSecure:
    """Get the global prompt cache instance."""
    global _prompt_cache
    if _prompt_cache is None:
        _prompt_cache = PromptSecure()
    return _prompt_cache


# ✅ Alias for compatibility with classify.py
get_prompt_secure = get_prompt_cache