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
        logger.debug("gmail.unimportant › marking unimportant emails as read")
        count = 0
        
        # Deprecated: mailbox mutation is owned by gmail.action.
        count = sum(1 for item in state.get("classified", []) if item.get("action") == "read")
        logger.debug("Unimportant count only; mailbox action delegated: %d", count)
        return {"unimportant_count": count}
    
    return mark_unimportant_as_read