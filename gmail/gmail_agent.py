from __future__ import annotations
# ai_agent/agents/gmail_agent.py
import os
import json
import logging
from typing import List, Dict, Optional, Any
from pathlib import Path
from datetime import datetime


from .safety import evaluate_read, protection_reason, enforce_read_policy
from .cache_sender import SenderCache
from .action import EmailActionExecutor

logger = logging.getLogger(__name__)

# Categories that the classify node considers non-important.
# Kept in one place so gmail_agent and classify stay in sync.
# NOTE: "other" was removed - its configured default action is KEEP
# (uncategorised mail should be reviewed by the user, not silently read).
NON_IMPORTANT_CATEGORIES = {"marketing"}


class GmailAPI:
    """
    Agent for fetching and triaging Gmail emails.

    Importance decisions are now fully delegated to the classify node
    (via `apply_classification`), which already has its own self-learning
    structured pattern cache.  GmailAPI adds a second, complementary
    self-learning layer: a sender-level importance cache that short-circuits
    even the classify node for already-known senders.

    Flow per email
    ──────────────
    1. Check shared SenderCache     →  known sender? use cached verdict.
    2. Unknown sender               →  classify node runs (LLM or pattern cache).
    3. Learn result into the shared SenderCache for next time.
    4. Mark email READ in Gmail only if not important.
    """

    def __init__(self, settings, gmail_client):
        """
        Initialize GmailAPI with settings and a Gmail client.
        
        Args:
            settings: Settings object with configuration
            gmail_client: IMAP or Gmail API client with modify method
        """
        self.settings = settings
        self.gmail_client = gmail_client
        self.service = gmail_client  # For backward compatibility

        self._sender_cache = SenderCache()

        # Receipts drop folder — read from Settings (.env-driven via
        # AI_AGENT_DATA_DIR / base_dir), never hardcoded. This is where
        # FINANCE/"generate" emails get written as JSON receipts for
        # ExpensesAgent to pick up on its next scheduled scan.
        receipts_dir = getattr(settings, "receipts_dir", None)
        if not receipts_dir:
            logger.warning(
                "settings.receipts_dir not found — falling back to "
                "./gmail/receipts (relative to current working directory). "
                "Set AI_AGENT_DATA_DIR in .env to control this explicitly."
            )
            receipts_dir = Path(os.getenv("GMAIL_GENERATED_RECEIPT_PATH", "gmail/receipts"))
        self.receipts_dir = Path(receipts_dir)
        self.receipts_dir.mkdir(parents=True, exist_ok=True)
        logger.debug(f"Email receipt drop folder: {self.receipts_dir}")

    # ------------------------------------------------------------------ #
    # Public: called by UnifiedGmailAPI after classify node runs        #
    # ------------------------------------------------------------------ #

    def apply_classification(self, classified: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Execute the final mailbox and expense actions through one owner."""
        if not self.gmail_client:
            return {"status": "error", "message": "Gmail not authenticated", "marked_read": 0}

        executor = EmailActionExecutor(self.gmail_client, self.receipts_dir)
        return executor.execute(classified)

    def _write_receipt_json(self, item: Dict[str, Any], sender: str) -> Optional[Path]:
        """Compatibility wrapper; receipt writes are owned by EmailActionExecutor."""
        return EmailActionExecutor(self.gmail_client, self.receipts_dir).write_receipt_json(item, sender)

    @staticmethod
    def _get_header_value(msg: Dict, header_name: str) -> str:
        """Pull a header value out of a raw Gmail message dict."""
        try:
            headers = msg.get('payload', {}).get('headers', [])
            for h in headers:
                if h.get('name', '').lower() == header_name.lower():
                    return h.get('value', '')
        except Exception:
            pass
        return ""

    @staticmethod
    def _get_body_snippet(msg: Dict, max_chars: int = 500) -> str:
        """
        Best-effort plain-text body snippet for context, used only as a
        fallback hint if ExpensesAgent needs to LLM-extract a missing field.
        Does not attempt full MIME parsing — just enough for context.
        """
        try:
            snippet = msg.get('snippet', '')
            if snippet:
                return snippet[:max_chars]
        except Exception:
            pass
        return ""

    # ------------------------------------------------------------------ #
    # Public: standalone fetch (used by UnifiedGmailAPI graph fetch node)
    # ------------------------------------------------------------------ #

    def fetch_unread(self, max_results: int = 50) -> List[Dict]:
        """Fetch raw unread messages from Gmail. No classification here."""
        if not self.gmail_client:
            return []
        try:
            messages = self.gmail_client.list_unread(max_results=max_results)
            raw = []
            for msg in messages:
                try:
                    # Get full message
                    full_msg = self.gmail_client.get_message(msg['id'])
                    raw.append(full_msg)
                except Exception as e:
                    logger.error(f"Error fetching message {msg['id']}: {e}")
            logger.debug(f"Fetched {len(raw)} unread messages")
            return raw
        except Exception as e:
            logger.error(f"Error fetching messages: {e}")
            return []

    def get_unread_count(self) -> int:
        """Get count of unread emails."""
        if not self.gmail_client:
            return 0
        try:
            return self.gmail_client.get_unread_count()
        except Exception as e:
            logger.error(f"Error getting unread count: {e}")
            return 0

    # ------------------------------------------------------------------ #
    # Private helpers                                                      #
    # ------------------------------------------------------------------ #

    # ------------------------------------------------------------------ #
    # Backwards-compatibility shim                                        #
    # ------------------------------------------------------------------ #

    def process_emails(self, max_results: int = 50) -> Dict[str, Any]:
        """Compatibility shim. It fetches only and never marks mail read."""
        if not self.gmail_client:
            return {
                "status": "error",
                "message": "Gmail not authenticated",
                "processed": 0,
                "marked_read": 0,
            }

        raw_messages = self.fetch_unread(max_results)
        return {
            "status": "success",
            "processed": len(raw_messages),
            "marked_read": 0,
            "message": f"Fetched {len(raw_messages)} unread emails; no action taken",
            "sender_cache_stats": self._sender_cache.stats(),
        }

    @staticmethod
    def _extract_header(msg, name: str) -> str:
        """Pull a header out of a raw message: an email.message.Message (what the
        IMAP client / classify node produce) or a Gmail-API style dict."""
        try:
            if hasattr(msg, "is_multipart"):  # email.message.Message
                value = msg.get(name, "")
                if value:
                    return str(value)
            headers = msg.get('payload', {}).get('headers', [])
            for h in headers:
                if h.get('name', '').lower() == name.lower():
                    return h['value']
        except Exception:
            pass
        return ""

    @staticmethod
    def _extract_sender(msg) -> str:
        """Pull the From header out of a raw message ('unknown' if absent).
        Previously this only understood Gmail-API dicts, so for the
        email.message.Message objects the pipeline really uses it always
        returned 'unknown' and every sender shared one cache entry."""
        return GmailAPI._extract_header(msg, "From") or "unknown"


# Export the class
__all__ = ['GmailAPI']