# ai_agent/gmail/fetch.py
"""Fetch unread emails from Gmail, filtering out already processed ones."""

import logging
from typing import Dict, List

from .state import GmailState
from .processed_tracker import get_processed_tracker

logger = logging.getLogger(__name__)


def create_fetch_node(gmail_agent):
    """Create the fetch node for the Gmail processing graph."""
    
    def fetch_emails(state: GmailState) -> Dict:
        logger.info("gmail.fetch › fetching unread emails")
        
        # Get the tracker
        tracker = get_processed_tracker()
        
        # Fetch raw messages
        max_results = state.get("max_results", 50)
        raw_messages = gmail_agent.fetch_unread(max_results)
        
        if not raw_messages:
            logger.info("No unread emails found")
            return {"raw_messages": [], "total_emails": 0}
        
        # ✅ Filter out already processed emails
        new_messages = []
        skipped_count = 0
        
        for msg in raw_messages:
            msg_id = msg.get("id", "")
            if not msg_id:
                continue
            
            if tracker.is_processed(msg_id):
                skipped_count += 1
                logger.debug(f"⏭️ Skipping already processed email: {msg_id[:10]}...")
            else:
                new_messages.append(msg)
        
        logger.info(
            f"📬 Fetched {len(raw_messages)} unread emails, "
            f"{skipped_count} already processed, "
            f"{len(new_messages)} new"
        )
        
        return {
            "raw_messages": new_messages,
            "total_emails": len(new_messages),
            "skipped_processed": skipped_count,
        }
    
    return fetch_emails