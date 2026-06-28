# ai_agent/gmail/cache_sender.py
"""
Sender importance cache for email classification.
Self-learning sender cache with .env configuration.
"""

import os
import json
import logging
import re
from pathlib import Path
from datetime import datetime
from typing import Dict, Optional
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)


class SenderCache:
    """
    Self-learning sender cache: remembers whether a sender is important.
    Storage format (JSON):
    {
        "sender@example.com": {
            "is_important": false,
            "category": "marketing",
            "seen": 12,
            "last_seen": "2026-06-28T17:31:59"
        },
        ...
    }
    """

    def __init__(self, cache_path: Optional[Path] = None):
        # Read from .env or use default
        if cache_path is None:
            sender_cache_path = os.getenv('GMAIL_SENDER_CACHE')
            
            if sender_cache_path:
                if not sender_cache_path.startswith('/') and not sender_cache_path.startswith('~'):
                    home = Path.home()
                    cache_path = home / ".ai_agent" / sender_cache_path
                else:
                    cache_path = Path(sender_cache_path).expanduser()
            else:
                # Default: ~/.ai_agent/cache_gmail_sender.json
                home = Path.home()
                cache_path = home / ".ai_agent" / "cache_gmail_sender.json"
        
        self._path = cache_path
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._data: Dict[str, Dict] = {}
        self._load_data()  # ✅ Call _load_data (not _load)

    # ─── PUBLIC API ────────────────────────────────────────────────────────

    def get(self, sender: str) -> Optional[bool]:
        """Return cached is_important for sender, or None if unknown."""
        key = self._normalise(sender)
        entry = self._data.get(key)
        if entry is None:
            return None
        return entry.get("is_important")

    def learn(self, sender: str, is_important: bool, category: str = "") -> None:
        """Record what the classify node decided for this sender."""
        key = self._normalise(sender)
        existing = self._data.get(key, {})
        self._data[key] = {
            "is_important": is_important,
            "category": category,
            "seen": existing.get("seen", 0) + 1,
            "last_seen": datetime.now().isoformat(timespec="seconds"),
        }
        self._save_data()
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

    def get_stats(self) -> Dict[str, any]:
        """Get detailed stats."""
        return self.stats()

    # ─── PRIVATE HELPERS ──────────────────────────────────────────────────

    @staticmethod
    def _normalise(sender: str) -> str:
        """Lower-case and strip display name, keep only email address."""
        if not sender:
            return "unknown"
        match = re.search(r'[\w.+-]+@[\w.-]+', sender.lower())
        return match.group() if match else sender.lower().strip()

    def _load_data(self) -> None:
        """Load sender cache from file."""
        if self._path.exists():
            try:
                with open(self._path, 'r') as f:
                    self._data = json.load(f)
                logger.info(f"📘 SenderCache loaded: {len(self._data)} senders from {self._path.name}")
            except Exception as e:
                logger.warning(f"Could not load sender cache: {e} — starting fresh")
                self._data = {}
        else:
            logger.info(f"📘 SenderCache: no existing file at {self._path.name}, starting fresh")

    def _save_data(self) -> None:
        """Save sender cache to file."""
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._path, 'w') as f:
                json.dump(self._data, f, indent=2)
        except Exception as e:
            logger.warning(f"Could not save sender cache: {e}")