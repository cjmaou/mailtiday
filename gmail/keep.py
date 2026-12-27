from __future__ import annotations
# ai_agent/agents/gmail/keep.py
"""Keep personal emails unread."""
import logging
from typing import Dict

from .state import GmailState

logger = logging.getLogger(__name__)


def create_keep_node():
    """Create node that counts kept emails."""
    
    def keep_emails(state: GmailState) -> Dict:
        count = sum(1 for c in state.get("classified", []) if c.get("action") == "keep")
        logger.debug(f"Kept {count} emails unread")
        return {"kept_unread_count": count}
    
    return keep_emails