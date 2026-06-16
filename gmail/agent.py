# ai_agent/agents/gmail/agent.py
"""UnifiedGmailAgent wrapper class."""
import logging
import threading
from typing import Any, Dict

from .state import create_initial_state
from .graph import build_unified_gmail_graph

logger = logging.getLogger(__name__)


class UnifiedGmailAgent:
    """Single agent for all Gmail processing."""

    def __init__(self, settings, gmail_agent, expenses_agent, llm_client):
        self.settings = settings
        self.gmail_agent = gmail_agent
        self.expenses_agent = expenses_agent
        self.llm_client = llm_client
        self._graph = build_unified_gmail_graph(gmail_agent, expenses_agent, llm_client, settings)
        self._lock = threading.Lock()
        logger.info("UnifiedGmailAgent ready")

    def run(self, max_results: int = 50) -> Dict[str, Any]:
        """Run complete Gmail processing."""
        if not self._lock.acquire(blocking=False):
            return {"status": "skipped", "reason": "already running"}

        try:
            if not self.gmail_agent or not self.gmail_agent.service:
                return {"status": "error", "message": "Gmail not authenticated"}

            logger.info("=" * 40)
            logger.info("UNIFIED GMAIL AGENT STARTED")
            logger.info("=" * 40)

            initial_state = create_initial_state(max_results)
            final_state = self._graph.invoke(initial_state)
            
            if isinstance(final_state, dict):
                result = final_state.get("result", {})
                if not result:
                    result = {
                        "status": "success",
                        "scanned": len(final_state.get("classified", [])),
                        "receipts_saved": len(final_state.get("receipt_paths", [])),
                        "expenses_total": final_state.get("expenses_result", {}).get("total_amount", 0),
                    }
                return result
            else:
                return {"status": "error", "message": "Invalid graph output", "scanned": 0}

        except Exception as e:
            logger.error(f"UnifiedGmail error: {e}", exc_info=True)
            return {"status": "error", "message": str(e), "scanned": 0}
        finally:
            self._lock.release()