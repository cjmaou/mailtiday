from __future__ import annotations

"""Sender importance observations persisted through the shared MemoryStore."""

import logging
import re
from datetime import datetime
from typing import Dict, Optional

from learning.memory_store import MemoryStore
from utils.env_loader import load_project_env  # noqa: F401

logger = logging.getLogger(__name__)


class SenderCache:
    def __init__(self, *, account_id: str = "profile"):
        self._memory = MemoryStore(account_id=account_id)
        self._path = self._memory.path

    def _normalise(self, sender: str) -> str:
        if not sender:
            return "unknown"
        match = re.search(r"[\w.+-]+@[\w.-]+", sender.lower())
        return match.group() if match else sender.lower().strip()

    def get(self, sender: str) -> Optional[bool]:
        entry = self._memory.read("senders").get(self._normalise(sender))
        return entry.get("is_important", False) if entry is not None else None

    def learn(self, sender: str, is_important: bool, category: str = "") -> None:
        key = self._normalise(sender)
        with self._memory.edit("senders") as groups:
            existing = groups["senders"].get(key, {})
            groups["senders"][key] = {
                "is_important": is_important,
                "category": category,
                "seen": existing.get("seen", 0) + 1,
                "last_seen": datetime.now().isoformat(timespec="seconds"),
                "source": "model_observation",
            }
        logger.debug("Sender observation updated for %s", key)

    def stats(self) -> Dict[str, int]:
        data = self.get_all()
        important = sum(1 for value in data.values() if value.get("is_important", False))
        return {
            "total_senders": len(data),
            "important_senders": important,
            "non_important_senders": len(data) - important,
        }

    def clear(self) -> None:
        self._memory.clear("senders")
        logger.debug("Sender observations cleared")

    def get_all(self) -> Dict[str, Dict]:
        return self._memory.read("senders")


_sender_cache = None


def get_sender_cache() -> SenderCache:
    global _sender_cache
    if _sender_cache is None:
        _sender_cache = SenderCache()
    return _sender_cache
