from __future__ import annotations
# ai_agent/gmail/fetch.py
"""Fetch unread emails from Gmail."""

import logging
import os
from typing import Dict, List
from .state import GmailState

logger = logging.getLogger(__name__)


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