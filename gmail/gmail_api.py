# ai_agent/agents/gmail_agent.py
import os
import json
import base64
import logging
import pickle
import re
import time
from typing import List, Dict, Optional, Any
from pathlib import Path
from datetime import datetime
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from .cache_sender import SenderCache
from .cache_pattern import get_pattern_cache
from .prompt_secure import get_prompt_secure


logger = logging.getLogger(__name__)

# Categories that the classify node considers non-important.
# Kept in one place so gmail_agent and classify stay in sync.
# FIXED: was {"marketing", "other"} — "other" is the generic catch-all
# bucket, not marketing, and was getting the same auto-read default as
# marketing. Only marketing should auto-default to read; everything else
# (including "other") now defaults to important/keep.
NON_IMPORTANT_CATEGORIES = {"marketing"}


class SenderImportanceCache:
    """
    Persistent self-learning cache: remembers whether a sender
    is important or not so we never call the LLM twice for the same address.

    Storage format (JSON):
    {
        "sender@example.com": {
            "is_important": false,
            "category": "marketing",
            "seen": 12,
            "last_seen": "2026-06-16T17:31:59"
        },
        ...
    }
    """

    def __init__(self, cache_path: Path):
        self._path = cache_path
        self._data: Dict[str, Dict] = {}
        self._load()

    # ------------------------------------------------------------------ #
    # Public API                                                           #
    # ------------------------------------------------------------------ #

    def get(self, sender: str) -> Optional[bool]:
        """Return cached is_important for sender, or None if unknown."""
        key = self._normalise(sender)
        entry = self._data.get(key)
        if entry is None:
            return None
        return entry["is_important"]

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
        self._save()
        logger.debug(f"📘 SenderCache learned: {key} → is_important={is_important} ({category})")

    def stats(self) -> Dict[str, int]:
        total = len(self._data)
        important = sum(1 for v in self._data.values() if v["is_important"])
        return {
            "total_senders": total,
            "important_senders": important,
            "non_important_senders": total - important,
        }

    # ------------------------------------------------------------------ #
    # Private helpers                                                      #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _normalise(sender: str) -> str:
        """Lower-case and strip display name, keep only email address."""
        match = re.search(r'[\w.+-]+@[\w.-]+', sender.lower())
        return match.group() if match else sender.lower().strip()

    def _load(self) -> None:
        if self._path.exists():
            try:
                with open(self._path, "r") as f:
                    self._data = json.load(f)
                logger.info(f"📘 SenderImportanceCache loaded: {len(self._data)} senders from {self._path.name}")
            except Exception as e:
                logger.warning(f"Could not load sender cache: {e} — starting fresh")
                self._data = {}
        else:
            logger.info(f"📘 SenderImportanceCache: no existing file at {self._path.name}, starting fresh")

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._path, "w") as f:
                json.dump(self._data, f, indent=2)
        except Exception as e:
            logger.warning(f"Could not save sender cache: {e}")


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
    1. Check SenderImportanceCache  →  known sender? use cached verdict.
    2. Unknown sender               →  classify node runs (LLM or pattern cache).
    3. Learn result into SenderImportanceCache for next time.
    4. Mark email READ in Gmail only if not important.
    """

    SCOPES = ['https://www.googleapis.com/auth/gmail.modify']

    def __init__(self, settings, llm_client):
        self.settings = settings
        self.llm_client = llm_client
        self.service = None

        # Self-learning sender cache — path comes from settings if available,
        # otherwise defaults to a sibling file next to the token.
        cache_path = Path(
            getattr(settings, "gmail_sender_cache", None)
            or Path(settings.gmail_token).parent / "sender_importance_cache.json"
        )
        self._sender_cache = SenderImportanceCache(cache_path)

        self._authenticate()

    # ------------------------------------------------------------------ #
    # Authentication                                                       #
    # ------------------------------------------------------------------ #

    def _authenticate(self):
        """Authenticate with Gmail API using secure JSON token structure."""
        creds = None

        token_path = Path(self.settings.gmail_token)
        creds_path = Path(self.settings.gmail_credentials)

        # Backwards-compatibility: migrate legacy .pickle token to .json
        if token_path.suffix == '.json' and not token_path.exists():
            legacy_pickle_path = token_path.with_suffix('.pickle')
            if legacy_pickle_path.exists():
                try:
                    logger.info(f"Migrating legacy session data from {legacy_pickle_path.name} to JSON format...")
                    with open(legacy_pickle_path, 'rb') as old_token:
                        creds = pickle.load(old_token)
                    if creds and creds.valid:
                        with open(token_path, 'w') as new_token:
                            new_token.write(creds.to_json())
                        legacy_pickle_path.unlink()
                        logger.info("Session state migrated to JSON safely. Removed legacy pickle file.")
                except Exception as e:
                    logger.warning(f"Could not convert legacy pickle configuration format: {e}")
                    creds = None

        if token_path.exists():
            try:
                creds = Credentials.from_authorized_user_file(str(token_path), self.SCOPES)
                logger.info("Gmail credentials loaded from token JSON")
            except Exception as e:
                logger.warning(f"Error loading token from JSON: {e}")

        if not creds or not creds.valid:
            try:
                if creds and creds.expired and creds.refresh_token:
                    creds.refresh(Request())
                    logger.info("Gmail credentials refreshed")
                else:
                    if not creds_path.exists():
                        logger.error(f"Credentials file not found: {creds_path}")
                        logger.info("Please download credentials.json from Google Cloud Console")
                        return
                    flow = InstalledAppFlow.from_client_secrets_file(str(creds_path), self.SCOPES)
                    creds = flow.run_local_server(port=8080)
                    logger.info("Gmail authentication completed")

                with open(token_path, 'w') as token:
                    token.write(creds.to_json())
                    logger.info("Saved fresh session context to token JSON")

            except Exception as e:
                logger.error(f"Authentication failed: {e}")
                return

        try:
            self.service = build('gmail', 'v1', credentials=creds)
            logger.info("Gmail service initialized successfully")
        except Exception as e:
            logger.error(f"Failed to build Gmail service: {e}")

    # ------------------------------------------------------------------ #
    # Public: called by UnifiedGmailAPI after classify node runs        #
    # ------------------------------------------------------------------ #

    def apply_classification(self, classified: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Consume the output of the classify node and:
          - write a JSON receipt file for any email with action="generate"
            (bank transactions / purchases) so ExpensesAgent picks it up
            on its next scheduled folder scan
          - mark non-important emails as READ in Gmail
          - update the sender importance cache

        This replaces the old process_emails + _analyze_importance pair.
        No LLM calls happen here — all intelligence comes from classify.py.

        Args:
            classified: list of dicts produced by create_classify_node

        Returns:
            summary dict with counts and cache stats

        Note: receipt generation for action="generate" emails is handled
        entirely by generate.py's TransactionProcessor chain, which runs
        as part of the same graph invocation (classify → download →
        generate → process). This method does not touch receipts at all —
        doing so here would duplicate generate.py's ReceiptGenerator and
        risk double-counted expenses.
        """
        if not self.service:
            return {"status": "error", "message": "Gmail not authenticated", "marked_read": 0}

        marked_read = 0
        cache_hits = 0
        errors = []

        for item in classified:
            msg_id = item.get("id", "")
            sender = self._extract_sender(item.get("msg", {}))
            category = item.get("category", "other")
            is_important = category not in NON_IMPORTANT_CATEGORIES

            # Check sender cache first
            cached = self._sender_cache.get(sender)
            if cached is not None:
                cache_hits += 1
                # Trust the cache but allow the classify result to override
                # if the category has changed (e.g. sender now sends bank txns)
                if cached != is_important:
                    logger.info(
                        f"📘 SenderCache override: {sender} was {cached}, "
                        f"classify says {is_important} ({category})"
                    )
                    # classify node wins — update cache
                    self._sender_cache.learn(sender, is_important, category)
            else:
                # New sender — learn from classify result
                self._sender_cache.learn(sender, is_important, category)

            # Act on the verdict
            if not is_important:
                try:
                    self.service.users().messages().modify(
                        userId='me',
                        id=msg_id,
                        body={'removeLabelIds': ['UNREAD']}
                    ).execute()
                    marked_read += 1
                    logger.info(f"📭 Marked READ: {msg_id[:10]}… sender={sender} category={category}")
                except HttpError as e:
                    logger.error(f"Failed to mark {msg_id} as read: {e}")
                    errors.append(str(e))
            else:
                logger.info(f"📬 Kept UNREAD: {msg_id[:10]}… sender={sender} category={category}")

        cache_stats = self._sender_cache.stats()
        logger.info(
            f"📘 SenderCache stats: {cache_stats['total_senders']} senders known, "
            f"{cache_hits} cache hits this run"
        )

        return {
            "status": "success",
            "marked_read": marked_read,
            "cache_hits": cache_hits,
            "sender_cache_stats": cache_stats,
            "errors": errors,
        }

    # ------------------------------------------------------------------ #
    # Public: standalone fetch (used by UnifiedGmailAPI graph fetch node)
    # ------------------------------------------------------------------ #

    def fetch_unread(self, max_results: int = 50) -> List[Dict]:
        """Fetch raw unread messages from Gmail. No classification here."""
        if not self.service:
            return []
        try:
            results = self.service.users().messages().list(
                userId='me', labelIds=['INBOX'], q='is:unread', maxResults=max_results
            ).execute()
            messages = results.get('messages', [])
            raw = []
            for m in messages:
                try:
                    msg = self.service.users().messages().get(userId='me', id=m['id']).execute()
                    raw.append(msg)
                except HttpError as e:
                    logger.error(f"Error fetching message {m['id']}: {e}")
            logger.info(f"Fetched {len(raw)} unread messages")
            return raw
        except HttpError as e:
            logger.error(f"Gmail API error fetching messages: {e}")
            return []

    def get_unread_count(self) -> int:
        """Get count of unread emails."""
        if not self.service:
            return 0
        try:
            results = self.service.users().messages().list(
                userId='me', labelIds=['INBOX'], q='is:unread'
            ).execute()
            return len(results.get('messages', []))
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
        """
        Shim for callers (e.g. account_manager) that still call process_emails().

        Fetches unread messages, runs a lightweight self-contained importance
        check using only the sender cache (no LLM), then marks non-important
        emails as READ and updates the cache.

        For full classify-node intelligence (pattern cache + LLM), use
        UnifiedGmailAPI.run() instead.
        """
        if not self.service:
            return {
                "status": "error",
                "message": "Gmail not authenticated",
                "processed": 0,
                "marked_read": 0,
            }

        raw_messages = self.fetch_unread(max_results)
        if not raw_messages:
            return {"status": "success", "message": "No unread emails found", "processed": 0, "marked_read": 0}

        marked_read = 0
        for msg in raw_messages:
            sender = self._extract_sender(msg)
            cached = self._sender_cache.get(sender)

            if cached is None:
                # Unknown sender — conservative default: keep unread until
                # the full classify pipeline has seen and learned this sender.
                is_important = True
                self._sender_cache.learn(sender, is_important, category="unknown")
            else:
                is_important = cached

            if not is_important:
                try:
                    self.service.users().messages().modify(
                        userId='me',
                        id=msg['id'],
                        body={'removeLabelIds': ['UNREAD']}
                    ).execute()
                    marked_read += 1
                    logger.info(f"📭 process_emails marked READ: {msg['id'][:10]}… ({sender})")
                except HttpError as e:
                    logger.error(f"Failed to mark {msg['id']} as read: {e}")

        return {
            "status": "success",
            "processed": len(raw_messages),
            "marked_read": marked_read,
            "message": f"Processed {len(raw_messages)} emails, marked {marked_read} as read",
            "sender_cache_stats": self._sender_cache.stats(),
        }

    @staticmethod
    def _extract_sender(msg: Dict) -> str:
        """Pull the From header out of a raw Gmail message dict."""
        try:
            headers = msg.get('payload', {}).get('headers', [])
            for h in headers:
                if h.get('name', '').lower() == 'from':
                    return h['value']
        except Exception:
            pass
        return "unknown"
    def mark_as_read(self, msg_id: str) -> bool:
        """Mark a message as read and track it as processed."""
        if not self.service:
            return False
        
        try:
            self.service.users().messages().modify(
                userId='me',
                id=msg_id,
                body={'removeLabelIds': ['UNREAD']}
            ).execute()
            
            # ✅ Track as processed
            tracker = get_processed_tracker()
            tracker.mark_processed(msg_id)
            
            return True
        except HttpError as e:
            logger.error(f"Failed to mark {msg_id} as read: {e}")
            return False

# Export the class
__all__ = ['GmailAPI']
