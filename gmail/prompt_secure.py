from __future__ import annotations
# gmail/prompt_secure.py

import os
import json
import logging
from pathlib import Path
from typing import Optional, Dict, Any
from cryptography.fernet import Fernet
from utils.env_loader import load_project_env  # noqa: F401
logger = logging.getLogger(__name__)


class PromptSecure:
    """
    Secure prompt storage and retrieval.
    Stores encrypted prompt in config/fallback.enc
    """
    
    def __init__(self, config_dir: str = "config"):
        """
        Initialize prompt secure with config directory.
        
        Args:
            config_dir: Path to config directory (default: "config")
        """
        # ✅ Use config/ directory only
        self.config_dir = Path(config_dir)
        self.cache_file = self.config_dir / "fallback.enc"
        
        # Ensure config directory exists
        self.config_dir.mkdir(parents=True, exist_ok=True)
        
        self._cache: Optional[Dict[str, Any]] = None
        self._load_cache()
        
        logger.debug(f"PromptSecure initialized with: {self.cache_file}")
    
    def _load_cache(self):
        """Load and decrypt the prompt cache from config/fallback.enc."""
        if not self.cache_file.exists():
            logger.debug(f"Prompt cache not found: {self.cache_file}")
            self._cache = {}
            return
        
        try:
            key_str = os.getenv('ENCRYPTION_KEY')
            if not key_str:
                logger.warning("ENCRYPTION_KEY not found, cannot decrypt prompt cache")
                self._cache = {}
                return
            
            key = key_str.encode()
            cipher = Fernet(key)
            
            with open(self.cache_file, 'rb') as f:
                encrypted_data = f.read()
            
            decrypted = cipher.decrypt(encrypted_data)
            content = decrypted.decode('utf-8')
            
            # Store as a simple dict with the prompt
            self._cache = {
                "system_prompt": content,
                "version": "3.0",
                "last_updated": self._get_file_timestamp()
            }
            logger.info(f"✅ Loaded prompt from: {self.cache_file}")
            logger.info(f"   Length: {len(content)} characters")
            
        except Exception as e:
            logger.warning(f"Failed to load prompt cache: {e}")
            self._cache = {}
    
    def _get_file_timestamp(self) -> str:
        """Get the file modification timestamp."""
        if self.cache_file.exists():
            import datetime
            return datetime.datetime.fromtimestamp(self.cache_file.stat().st_mtime).isoformat()
        return "unknown"
    
    def load_prompts(self, prompt_data: dict):
        """
        Load prompts into cache and save to config/fallback.enc.
        
        Args:
            prompt_data: Dict with 'system_prompt' key
        """
        self._cache = prompt_data
        self._save_cache()
    
    def _save_cache(self) -> bool:
        """Encrypt and save the cache to config/fallback.enc."""
        if self._cache is None:
            return False
        
        try:
            key_str = os.getenv('ENCRYPTION_KEY')
            if not key_str:
                logger.warning("ENCRYPTION_KEY not found, cannot save prompt cache")
                return False
            
            key = key_str.encode()
            cipher = Fernet(key)
            
            # Ensure directory exists
            self.config_dir.mkdir(parents=True, exist_ok=True)
            
            # Get the prompt content
            content = self._cache.get('system_prompt', '')
            
            # Encrypt and save
            encrypted = cipher.encrypt(content.encode('utf-8'))
            
            with open(self.cache_file, 'wb') as f:
                f.write(encrypted)
            
            logger.info(f"✅ Saved prompt to: {self.cache_file}")
            logger.info(f"   Size: {len(encrypted)} bytes")
            logger.info(f"   Prompt length: {len(content)} characters")
            return True
            
        except Exception as e:
            logger.warning(f"Failed to save prompt cache: {e}")
            return False
    
    def get_prompt(self) -> Optional[str]:
        """Get the system prompt from cache."""
        if self._cache is None:
            self._load_cache()
        return self._cache.get('system_prompt') if self._cache else None
    
    def get_version(self) -> str:
        """Get the prompt version."""
        if self._cache is None:
            self._load_cache()
        return self._cache.get('version', 'unknown') if self._cache else 'unknown'
    
    def get_last_updated(self) -> str:
        """Get the last updated timestamp."""
        if self._cache is None:
            self._load_cache()
        return self._cache.get('last_updated', 'unknown') if self._cache else 'unknown'
    
    def clear(self):
        """Clear the cache and delete the file."""
        self._cache = {}
        if self.cache_file.exists():
            try:
                self.cache_file.unlink()
                logger.info(f"Cleared prompt cache: {self.cache_file}")
            except Exception as e:
                logger.warning(f"Failed to delete cache file: {e}")
    
    def get_stats(self) -> dict:
        """Get cache statistics."""
        prompt = self.get_prompt()
        return {
            "cache_file": str(self.cache_file),
            "config_dir": str(self.config_dir),
            "exists": self.cache_file.exists(),
            "has_prompt": bool(prompt),
            "prompt_length": len(prompt) if prompt else 0,
            "version": self.get_version(),
            "last_updated": self.get_last_updated(),
            "size": self.cache_file.stat().st_size if self.cache_file.exists() else 0,
        }


# ─── SINGLETON ──────────────────────────────────────────────────────────────

_prompt_cache = None


def get_prompt_cache(config_dir: str = "config") -> PromptSecure:
    """Get or create the global PromptSecure instance."""
    global _prompt_cache
    
    if _prompt_cache is None:
        _prompt_cache = PromptSecure(config_dir=config_dir)
    
    return _prompt_cache