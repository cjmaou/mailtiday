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

logger = logging.getLogger(__name__)


def received_timestamp(msg) -> float:
    """Best-effort 'when was this email sent' as a UTC epoch (0.0 if unknown).

    Reads the Date header from an email.message.Message-like object or a
    Gmail-API style dict. Dates more than a day in the future are treated as unknown so
    a bad Date header can't pin an email to the top of the list."""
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
    try:
        return int(str(msg.get("id", "")))
    except (TypeError, ValueError):
        return 0


def sort_newest_first(messages: List) -> List:
    """Newest first by Date header, ties (or missing dates) broken by UID, highest first."""
    return sorted(messages, key=lambda m: (received_timestamp(m), _uid_key(m)), reverse=True)


def create_fetch_node(gmail_agent):
    """Create the fetch node for the Gmail processing graph."""
    
    def fetch_emails(state: GmailState) -> Dict:
        logger.info("gmail.fetch › fetching unread emails")
        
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
        
        # Query explicit adapter endpoints safely
        if hasattr(gmail_agent, 'fetch_all_unread'):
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
            logger.info("No unread emails found")
            return {"raw_messages": [], "total_emails": 0}
        
        # Tracker-based skipping is optional: by default every UNREAD email is
        # processed, even if tracker_email.json already lists it (the tracker keeps
        # being updated in collect_results). Enable skipping with
        # GMAIL_AGENT_SKIP_TRACKED=true.
        from gmail.account_manager import UnifiedTracker
        skip_tracked = UnifiedTracker.skip_enabled()
        new_messages = []
        skipped_count = 0
        reprocess_count = 0
        
        for msg in raw_messages:
            msg_id = msg.get("id", "")
            if not msg_id:
                continue
            
            already_tracked = UnifiedTracker.is_processed(str(msg_id))
            if skip_tracked and already_tracked:
                skipped_count += 1
                continue
            if already_tracked:
                reprocess_count += 1
            new_messages.append(msg)
                
        # Newest first, and BEFORE the max_results cap so the cap keeps the most
        # recent emails instead of whatever order the IMAP search happened to return.
        new_messages = sort_newest_first(new_messages)
        if len(new_messages) > max_results:
            new_messages = new_messages[:max_results]
        
        logger.info(
            f"📬 Fetched {len(raw_messages)} unread emails: {len(new_messages)} to process "
            f"({reprocess_count} previously tracked, being re-processed), "
            f"{skipped_count} skipped (tracker skip {'ON' if skip_tracked else 'OFF'})"
        )
        
        return {
            "raw_messages": new_messages,
            "total_emails": len(new_messages),
        }

    return fetch_emails