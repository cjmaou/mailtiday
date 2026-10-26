from __future__ import annotations
# ai_agent/gmail/cache_sender.py
"""
Sender importance cache.
Stored in ~/.gmail_agent/cache/
"""

import os
import json
import logging
import re
from pathlib import Path
from datetime import datetime
from typing import Dict, Optional
from utils.env_loader import load_project_env  # noqa: F401

logger = logging.getLogger(__name__)


def get_cache_dir() -> Path:
    """Get the cache directory (~/.gmail_agent/cache/)."""
    home = Path.home()
    cache_dir = home / ".gmail_agent" / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir


class SenderCache:
    """
    Self-learning sender cache: remembers whether a sender is important.
    """
    
    def __init__(self):
        # ✅ Store in ~/.gmail_agent/cache/
        cache_dir = get_cache_dir()
        self._path = cache_dir / "sender_cache.json"
        self._data: Dict[str, Dict] = {}
        self._load()
    
    def _normalise(self, sender: str) -> str:
        """Lower-case and strip display name, keep only email address."""
        if not sender:
            return "unknown"
        match = re.search(r'[\w.+-]+@[\w.-]+', sender.lower())
        return match.group() if match else sender.lower().strip()
    
    def _load(self) -> None:
        """Load sender cache from file."""
        if self._path.exists():
            try:
                with open(self._path, 'r') as f:
                    self._data = json.load(f)
                logger.info(f"📘 SenderCache loaded: {len(self._data)} senders from {self._path}")
            except Exception as e:
                logger.warning(f"Could not load sender cache: {e} — starting fresh")
                self._data = {}
        else:
            logger.info(f"📘 SenderCache: no existing file at {self._path}, starting fresh")
    
    def _save(self) -> None:
        """Save sender cache to file."""
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._path, 'w') as f:
                json.dump(self._data, f, indent=2)
        except Exception as e:
            logger.warning(f"Could not save sender cache: {e}")
    
    def get(self, sender: str) -> Optional[bool]:
        """Return cached is_important for sender, or None if unknown."""
        key = self._normalise(sender)
        entry = self._data.get(key)
        if entry is None:
            return None
        return entry.get("is_important", False)
    
    def learn(self, sender: str, is_important: bool, category: str = "") -> None:
        """Record what was decided for this sender."""
        key = self._normalise(sender)
        existing = self._data.get(key, {})
        self._data[key] = {
            "is_important": is_important,
            "category": category,
            "seen": existing.get("seen", 0) + 1,
            "last_seen": datetime.now().isoformat(timespec="seconds"),
        }
        self._save()
        logger.debug(f"📘 SenderCache learned: {key} → is_important={is_important} ({category})")
    
    def stats(self) -> Dict[str, int]:
        """Get cache statistics."""
        total = len(self._data)
        important = sum(1 for v in self._data.values() if v.get("is_important", False))
        return {
            "total_senders": total,
            "important_senders": important,
            "non_important_senders": total - important,
        }
    
    def clear(self):
        """Clear all sender data."""
        self._data = {}
        if self._path.exists():
            self._path.unlink()
        logger.info("Sender cache cleared")
    
    def get_all(self) -> Dict[str, Dict]:
        """Get all sender data."""
        return self._data.copy()


# Global instance
_sender_cache = None


def get_sender_cache() -> SenderCache:
    """Get the global sender cache instance."""
    global _sender_cache
    if _sender_cache is None:
        _sender_cache = SenderCache()
    return _sender_cache