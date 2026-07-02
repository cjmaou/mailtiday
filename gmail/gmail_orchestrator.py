# ai_agent/agents/gmail/agent.py
"""UnifiedGmailAPI wrapper class."""
import logging
import threading
from typing import Any, Dict

from .state import create_initial_state
from .graph import build_unified_gmail_graph

logger = logging.getLogger(__name__)


class UnifiedGmailAPI:
    """
    Single agent for all Gmail processing.

    Processing order
    ────────────────
    1. graph fetch node   — fetches raw unread messages via gmail_agent.fetch_unread()
    2. graph classify node — classify.py runs pattern cache → LLM, self-learns patterns
    3. gmail_agent.apply_classification() — marks emails READ, self-learns sender cache
    4. graph expense/receipt nodes — downstream processing
    """

    def __init__(self, settings, gmail_agent, expenses_agent, llm_client):
        self.settings = settings
        self.gmail_agent = gmail_agent
        self.expenses_agent = expenses_agent
        self.llm_client = llm_client
        
        # ─── DEBUG: Log LLM client info ──────────────────────────────────────
        logger.info(f"📤 UnifiedGmailAPI received llm_client: {type(llm_client).__name__}")
        logger.info(f"   Has generate method: {hasattr(llm_client, 'generate')}")
        
        if llm_client is None:
            logger.error("❌ llm_client is None!")
            raise ValueError("llm_client must be provided")
        
        if not hasattr(llm_client, 'generate'):
            logger.error(f"❌ llm_client has no 'generate' method!")
            logger.info(f"   Available methods: {[m for m in dir(llm_client) if not m.startswith('_')]}")
            raise AttributeError("llm_client must have a 'generate' method")
        # ─── End debug ──────────────────────────────────────────────────────
        
        self._graph = build_unified_gmail_graph(gmail_agent, expenses_agent, llm_client, settings)
        self._lock = threading.Lock()
        logger.info("UnifiedGmailAPI ready")

    def run(self, max_results: int = 50) -> Dict[str, Any]:
        """Run complete Gmail processing pipeline."""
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

            if not isinstance(final_state, dict):
                return {"status": "error", "message": "Invalid graph output", "scanned": 0}

            classified = final_state.get("classified", [])

            # ----------------------------------------------------------------
            # Delegate READ-marking + sender cache learning to gmail_agent.
            # This is the single place where importance is acted on — no
            # duplicate LLM calls, no separate _analyze_importance path.
            # ----------------------------------------------------------------
            triage_result = self.gmail_agent.apply_classification(classified)

            # ----------------------------------------------------------------
            # Build final result, surfacing both learning layers' stats
            # ----------------------------------------------------------------
            result = final_state.get("result", {})
            if not result:
                from .classify import _structured_cache  # import here to avoid circular
                pattern_stats = _structured_cache.get_stats()

                result = {
                    "status": "success",
                    "scanned": len(classified),
                    "marked_read": triage_result.get("marked_read", 0),
                    "receipts_saved": len(final_state.get("receipt_paths", [])),
                    "expenses_total": final_state.get("expenses_result", {}).get("total_amount", 0),
                    # ── self-learning stats ──────────────────────────────────
                    "pattern_cache": {
                        "total_patterns": pattern_stats.get("total_patterns", 0),
                        "cache_hits_this_run": sum(
                            1 for c in classified if c.get("reason") == "structured_pattern_hit"
                        ),
                        "llm_calls_this_run": sum(
                            1 for c in classified if c.get("reason") == "llm_classification"
                        ),
                    },
                    "sender_cache": triage_result.get("sender_cache_stats", {}),
                    "sender_cache_hits_this_run": triage_result.get("cache_hits", 0),
                }

            return result

        except Exception as e:
            logger.error(f"UnifiedGmail error: {e}", exc_info=True)
            return {"status": "error", "message": str(e), "scanned": 0}
        finally:
            self._lock.release()