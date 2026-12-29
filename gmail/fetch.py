from __future__ import annotations
# ai_agent/gmail/fetch.py
"""Fetch unread emails from Gmail."""

import logging
import os
import time
from datetime import timezone
from email.utils import parsedate_to_datetime
from typing import Dict, List
from .state import GmailState
from .ports import message_uid

logger = logging.getLogger(__name__)


def received_timestamp(msg) -> float:
    """Best-effort email arrival timestamp as a UTC epoch (0.0 if unknown).

    Prefers IMAP INTERNALDATE, falling back to the Date header from an
    email.message.Message-like object or Gmail-API style dict. Future Date
    headers are treated as unknown so malformed values cannot skew recency."""
    internal_date = getattr(msg, "_mailtiday_received_at", None)
    if internal_date is None and isinstance(msg, dict):
        internal_date = msg.get("_mailtiday_received_at")
    if internal_date is not None:
        try:
            return float(internal_date)
        except (TypeError, ValueError, OverflowError):
            pass
    raw = None
    try:
        raw = msg.get("Date")
    except Exception:
        pass
    if not raw:
        try:
            for h in msg.get("payload", {}).get("headers", []):
                if h.get("name", "").lower() == "date":
                    raw = h.get("value")
                    break
        except Exception:
            pass
    if not raw:
        return 0.0
    try:
        dt = parsedate_to_datetime(str(raw))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        ts = dt.timestamp()
        now = time.time()
        if ts > now + 86400:      # more than a day in the future: bogus header, treat as undated
            return 0.0
        return min(ts, now)       # small clock/timezone skew: clamp to now
    except Exception:
        return 0.0


def _uid_key(msg) -> int:
    """IMAP UIDs grow with arrival order within a mailbox - used as a tie-breaker."""
    return message_uid(msg.get("id", ""))


def sort_newest_first(messages: List) -> List:
    """Newest first by Date header, ties (or missing dates) broken by UID, highest first."""
    return sorted(messages, key=lambda m: (received_timestamp(m), _uid_key(m)), reverse=True)


def create_fetch_node(gmail_agent):
    """Create the fetch node for the Gmail processing graph."""
    
    def fetch_emails(state: GmailState) -> Dict:
        logger.debug("gmail.fetch › fetching unread emails")
        reprocess_since = state.get("reprocess_since")
        
        # 🐛 FIX: the original logic here was tautological when GMAIL_MAX_FETCH
        # was unset (looked up state["max_results"] via two different code
        # paths that always agreed), which just obscured what it does. This
        # is equivalent for the common case, but clearer about the actual
        # intent: GMAIL_MAX_FETCH lets an operator override which state key
        # holds the limit; otherwise fall back to state["max_results"].
        override_key = os.getenv("GMAIL_MAX_FETCH")
        if override_key and state.get(override_key) is not None:
            max_results = state.get(override_key)
        else:
            max_results = state.get("max_results", 50)
        
        # Explicit recent reprocessing fetches read and unread messages alike.
        if reprocess_since is not None and callable(getattr(gmail_agent, "fetch_recent", None)):
            raw_messages = gmail_agent.fetch_recent(reprocess_since)
        # Query explicit adapter endpoints safely
        elif hasattr(gmail_agent, 'fetch_all_unread'):
            raw_messages = gmail_agent.fetch_all_unread()
        elif hasattr(gmail_agent, 'fetch_unread'):
            # 🐛 FIX: GmailIMAPClient.fetch_unread() takes no arguments
            # beyond self (see imap_client.py) - calling it with a
            # positional max_results here would raise
            # "TypeError: fetch_unread() takes 1 positional argument but 2
            # were given" if this fallback branch were ever actually
            # reached (it's currently dead code since _SingleAccountView
            # always defines fetch_all_unread, but a real fallback path
            # shouldn't be one signature away from crashing). The
            # new_messages[:max_results] truncation below already applies
            # the limit, so no argument is needed here.
            raw_messages = gmail_agent.fetch_unread()
        elif hasattr(gmail_agent, 'fetch_emails'):
            raw_messages = gmail_agent.fetch_emails(max_results)
        else:
            logger.error("❌ No valid email retrieval engine detected on the targeted context client.")
            return {"raw_messages": [], "total_emails": 0, "error": "fetch method not available"}
        
        if not raw_messages:
            logger.debug("No unread emails found")
            return {"raw_messages": [], "total_emails": 0}
        
        new_messages = [m for m in raw_messages if m.get("id")]
        if reprocess_since is not None:
            new_messages = [m for m in new_messages if received_timestamp(m) >= reprocess_since]

        account = str(getattr(gmail_agent, "email", "") or "")
        tracker = None
        if account:
            from .processed_tracker import get_processed_tracker
            tracker = get_processed_tracker()
            if reprocess_since is None:
                new_messages = [
                    message for message in new_messages
                    if tracker.should_process(
                        account, str(message.get("id", "")), folder="INBOX",
                        uidvalidity=str(getattr(message, "_mailtiday_uidvalidity", "") or ""),
                    )
                ]

        # Newest first, and BEFORE the max_results cap so the cap keeps the most
        # recent emails instead of whatever order the IMAP search happened to return.
        new_messages = sort_newest_first(new_messages)
        if max_results is not None and len(new_messages) > max_results:
            new_messages = new_messages[:max_results]

        authorize = getattr(gmail_agent, "authorize_fetched_messages", None)
        if callable(authorize):
            new_messages = authorize(new_messages)

        if tracker is not None:
            claimed = []
            for message in new_messages:
                message_id = str(message.get("id", "") or "")
                uidvalidity = str(getattr(message, "_mailtiday_uidvalidity", "") or "")
                if tracker.claim(
                    account, message_id, folder="INBOX", uidvalidity=uidvalidity,
                    force=reprocess_since is not None,
                ):
                    claimed.append(message)
            new_messages = claimed
            state_account = account
        else:
            # Compatibility for standalone adapters without a stable mailbox ID.
            state_account = ""

        logger.debug(f"📬 {len(raw_messages)} unread email(s); claimed {len(new_messages)} for processing")
        
        return {
            "raw_messages": new_messages,
            "total_emails": len(new_messages),
            "tracker_account": state_account,
        }

    return fetch_emails