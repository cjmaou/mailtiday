from __future__ import annotations
# ai_agent/gmail/gmail_api.py
"""Gmail API wrapper for IMAP client."""

import logging
from typing import Dict, List, Any

from .safety import enforce_read_policy

logger = logging.getLogger(__name__)


class GmailAPI:
    """Gmail API wrapper that works with IMAP client."""
    
    def __init__(self, imap_client):
        self.imap_client = imap_client
        self.service = imap_client
        logger.info("GmailAPI initialized with IMAP client")
    
    def fetch_unread(self, max_results: int = 50) -> List[Dict]:
        """Fetch unread emails (READ-ONLY — does not mark messages as read)."""
        if not self.imap_client:
            return []
        
        try:
            # ✅ fetch_all_unread() already returns a list of fully-parsed
            #    message dicts in one pass — no need to search separately
            #    and re-fetch "latest unread" per id (which was also wrong:
            #    fetch_latest_unread() returns a LIST, not a single message,
            #    hence the "list indices must be integers or slices" error).
            messages = self.imap_client.fetch_all_unread()
            result = []
            for msg_data in messages[:max_results]:
                # Convert to format expected by graph
                result.append({
                    "id": str(msg_data["id"]),
                    "payload": {
                        "headers": [
                            {"name": "From", "value": msg_data.get("sender", "")},
                            {"name": "Subject", "value": msg_data.get("subject", "")},
                        ]
                    },
                    "snippet": msg_data.get("body", "")[:100],
                    "raw": msg_data.get("raw", b""),
                })
                # ❌ Removed the unconditional mark_as_read() that used to run here.
                #    Fetching must stay read-only; whether a message actually
                #    gets marked read is a decision made downstream in
                #    apply_classification(), based on the LLM's classification.
            return result
        except Exception as e:
            logger.error(f"Failed to fetch unread emails: {e}")
            return []
    
    def apply_classification(self, classified: List[Dict]) -> Dict:
        """Apply classification to emails."""
        marked_read = 0
        
        for item in classified:
            action = item.get("action", "")
            msg_id = item.get("id", "")
            
            if action == "read" and self.imap_client and msg_id:
                # 🛡️ Never auto-read protected / sensitive / low-confidence mail
                # (gmail/safety.py). Flips the item to KEEP.
                if enforce_read_policy(item):
                    continue
                try:
                    self.imap_client.mark_as_read(int(msg_id))
                    marked_read += 1
                except Exception as e:
                    logger.error(f"Failed to mark {msg_id} as read: {e}")
        
        return {"marked_read": marked_read, "cache_hits": 0, "sender_cache_stats": {}}
    
    def mark_as_read(self, msg_id: str) -> bool:
        """Mark email as read."""
        if not self.imap_client:
            return False
        try:
            self.imap_client.mark_as_read(int(msg_id))
            return True
        except Exception as e:
            logger.error(f"Failed to mark as read: {e}")
            return False
