# ai_agent/agents/gmail/fetch.py
"""Fetch unread emails from Gmail."""
import logging
from typing import Dict

from .state import GmailState

logger = logging.getLogger(__name__)


def create_fetch_node(gmail_agent):
    """Create node that fetches unread emails."""
    
    def fetch_emails(state: GmailState) -> Dict:
        logger.info("gmail.fetch › fetching unread emails")
        
        if not gmail_agent or not gmail_agent.service:
            return {"raw_messages": [], "errors": ["Gmail service not authenticated"]}
        
        messages = []
        try:
            results = gmail_agent.service.users().messages().list(
                userId="me",
                labelIds=["INBOX"],
                q="is:unread",
                maxResults=state.get("max_results", 50),
            ).execute()
            
            for ref in results.get("messages", []):
                try:
                    msg = gmail_agent.service.users().messages().get(
                        userId="me", id=ref["id"]
                    ).execute()
                    messages.append(msg)
                except Exception as e:
                    logger.error(f"Fetch msg error: {e}")
                    
        except Exception as e:
            logger.error(f"Fetch error: {e}")
            return {"raw_messages": [], "errors": [str(e)]}
        
        logger.info(f"Fetched {len(messages)} unread emails")
        return {"raw_messages": messages}
    
    return fetch_emails