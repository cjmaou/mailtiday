from __future__ import annotations
# ai_agent/agents/gmail/unimportant.py

"""Mark marketing/unimportant emails as read (keep in inbox, just mark read)."""
import logging
from typing import Dict

from .state import GmailState
from .helpers import mark_email_read
from .safety import enforce_read_policy

logger = logging.getLogger(__name__)


def create_unimportant_node(gmail_agent):
    """Create node that marks unimportant/marketing emails as read."""
    
    def mark_unimportant_as_read(state: GmailState) -> Dict:
        logger.info("gmail.unimportant › marking unimportant emails as read")
        count = 0
        
        for item in state.get("classified", []):
            # Handle 'read' action (marketing emails)
            if item.get("action") == "read":
                # 🛡️ Defence in depth (primary enforcement is in classify.py):
                # never auto-mark government / health / identity / sensitive mail,
                # or low-confidence guesses, as read. Flips the item to KEEP so
                # the keep node and the digest report it correctly.
                if enforce_read_policy(item):
                    continue
                email_id = item.get("id", "")
                if email_id and email_id != "unknown":
                    if mark_email_read(gmail_agent.service, email_id, msg=item.get("msg"), item=item):
                        count += 1
                        logger.info(f"Marked email as read: {email_id[:10]}...")
                else:
                    logger.warning(f"Skipping invalid email_id: {email_id}")
        
        logger.info(f"Marked {count} emails as read")
        return {"marked_read_count": count}
    
    return mark_unimportant_as_read