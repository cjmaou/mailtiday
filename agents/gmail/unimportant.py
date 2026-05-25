# ai_agent/agents/gmail/unimportant.py

"""Mark marketing/unimportant emails as read (keep in inbox, just mark read)."""
import logging
from typing import Dict

from .state import GmailState
from .helpers import mark_email_read

logger = logging.getLogger(__name__)


def create_unimportant_node(gmail_agent):
    """Create node that marks unimportant/marketing emails as read."""
    
    def mark_unimportant_as_read(state: GmailState) -> Dict:
        logger.info("gmail.unimportant › marking unimportant emails as read")
        count = 0
        
        for item in state.get("classified", []):
            # Handle both "archive" (old) and "read" (new) actions
            if item.get("action") in ["archive", "read"]:
                if mark_email_read(gmail_agent.service, item["id"]):
                    count += 1
                    logger.info(f"Marked email as read (kept in inbox): {item['id'][:10]}...")
        
        logger.info(f"Marked {count} unimportant emails as read")
        return {"marked_read_count": count}
    
    return mark_unimportant_as_read