# ai_agent/agents/gmail/process.py
"""Process receipts with expenses agent."""
import logging
from typing import Dict

from .state import GmailState

logger = logging.getLogger(__name__)


def create_process_node(expenses_agent):
    """Create node that processes receipts with expenses agent."""
    
    def process_receipts(state: GmailState) -> Dict:
        paths = state.get("receipt_paths", [])
        if not paths:
            return {"expenses_result": {"status": "no_receipts"}}
        
        logger.info(f"gmail.process › processing {len(paths)} receipts")
        try:
            result = expenses_agent.process_receipts()
            logger.info(f"Added: {result.get('successful', 0)} receipts, total ${result.get('total_amount', 0):.2f}")
            return {"expenses_result": result}
        except Exception as e:
            logger.error(f"Process error: {e}")
            return {"expenses_result": {"status": "error", "message": str(e)}}
    
    return process_receipts