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
        
        # Safe extraction fallback path string mapping lookups
        env_key = os.getenv("GMAIL_MAX_FETCH", "max_results")
        max_results = state.get(env_key) if state.get(env_key) is not None else state.get("max_results", 50)
        
        # Query explicit adapter endpoints safely
        if hasattr(gmail_agent, 'fetch_all_unread'):
            raw_messages = gmail_agent.fetch_all_unread()
        elif hasattr(gmail_agent, 'fetch_unread'):
            raw_messages = gmail_agent.fetch_unread(max_results)
        elif hasattr(gmail_agent, 'fetch_emails'):
            raw_messages = gmail_agent.fetch_emails(max_results)
        else:
            logger.error("❌ No valid email retrieval engine detected on the targeted context client.")
            return {"raw_messages": [], "total_emails": 0, "error": "fetch method not available"}
        
        if not raw_messages:
            logger.info("No unread emails found")
            return {"raw_messages": [], "total_emails": 0}
        
        # Filter out already processed emails using the unified tracker format
        from gmail.account_manager import UnifiedTracker
        new_messages = []
        skipped_count = 0
        
        for msg in raw_messages:
            msg_id = msg.get("id", "")
            if not msg_id:
                continue
            
            if UnifiedTracker.is_processed(str(msg_id)):
                skipped_count += 1
            else:
                new_messages.append(msg)
                
        if len(new_messages) > max_results:
            new_messages = new_messages[:max_results]
        
        logger.info(f"📬 Fetched {len(raw_messages)} unread emails, {skipped_count} already processed, {len(new_messages)} new")
        
        return {
            "raw_messages": new_messages,
            "total_emails": len(new_messages),
        }

    return fetch_emails