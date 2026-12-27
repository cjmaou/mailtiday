from __future__ import annotations
import json
import logging
from pathlib import Path
from datetime import datetime

logger = logging.getLogger("gmail.tracker")

class UnifiedTracker:
    @staticmethod
    def get_path() -> Path:
        """Centralized single source of truth path for tracking state."""
        base_path = Path.home() / ".gmail_agent" / "cache"
        base_path.mkdir(parents=True, exist_ok=True)
        return base_path / "tracker_email.json"

    @classmethod
    def is_processed(cls, message_id: str) -> bool:
        """Returns True if the message ID exists in the master tracker file."""
        path = cls.get_path()
        if not path.exists():
            return False
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return str(message_id) in data.get("emails", {})
        except Exception as e:
            logger.error(f"Error reading from tracker: {e}")
            return False

    @classmethod
    def mark_processed(cls, message_ids: list):
        """Commits multiple message IDs to tracker_email.json at once."""
        path = cls.get_path()
        try:
            data = {"emails": {}}
            if path.exists() and path.stat().st_size > 0:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            
            if "emails" not in data:
                data["emails"] = {}

            timestamp = datetime.now().isoformat()
            for msg_id in message_ids:
                data["emails"][str(msg_id)] = timestamp

            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            logger.debug(f"💾 Successfully committed {len(message_ids)} message IDs to unified tracker.")
        except Exception as e:
            logger.error(f"Failed to write to tracker file: {e}")