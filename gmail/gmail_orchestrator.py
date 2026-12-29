from __future__ import annotations
# ai_agent/gmail/gmail_orchestrator.py
"""UnifiedGmailAPI wrapper class."""
import logging
import threading
from typing import Any, Dict

from .state import create_initial_state
from .graph import build_unified_gmail_graph
from .gmail_api import GmailAPI

logger = logging.getLogger(__name__)


class UnifiedGmailAPI:
    """
    Single agent for all Gmail processing.
    """

    def __init__(self, settings, gmail_agent, expenses_agent, llm_client):
        self.settings = settings
        self.expenses_agent = expenses_agent
        self.llm_client = llm_client
        
        # ✅ If gmail_agent is an IMAP client, wrap it
        if gmail_agent and hasattr(gmail_agent, 'client') and not hasattr(gmail_agent, 'fetch_unread'):
            self.gmail_agent = GmailAPI(gmail_agent)
            logger.debug("✅ IMAP client wrapped with GmailAPI")
        else:
            self.gmail_agent = gmail_agent
        
        if llm_client is None:
            logger.error("❌ llm_client is None!")
            raise ValueError("llm_client must be provided")
        
        if not hasattr(llm_client, 'generate'):
            logger.error(f"❌ llm_client has no 'generate' method!")
            raise AttributeError("llm_client must have a 'generate' method")
        
        self._graph = build_unified_gmail_graph(self.gmail_agent, expenses_agent, llm_client, settings)
        self._lock = threading.Lock()
        logger.debug("UnifiedGmailAPI ready")

    def run(self, max_results: int | None = 50, *, reprocess_since: float | None = None) -> Dict[str, Any]:
        """Run complete Gmail processing pipeline."""
        if not self._lock.acquire(blocking=False):
            return {"status": "skipped", "reason": "already running"}

        try:
            if not self.gmail_agent:
                return {"status": "error", "message": "Gmail agent not available"}

            logger.debug("=" * 40)
            logger.debug("MAILTIDAY GMAIL PROCESSING STARTED")
            logger.debug("=" * 40)

            initial_state = create_initial_state(max_results, reprocess_since=reprocess_since)
            final_state = self._graph.invoke(initial_state)

            if not isinstance(final_state, dict):
                return {"status": "error", "message": "Invalid graph output", "scanned": 0}

            classified = final_state.get("classified", [])

            # Actions are executed once by the central Act pipeline node.
            triage_result = final_state.get("action_result", {
                "marked_read": final_state.get("marked_read_count", 0),
                "cache_hits": 0,
                "sender_cache_stats": {},
            })

            # ⚠️ NOTE: collect_results() (the "collect" node) returns a flat dict
            # {"status", "scanned", "saved", "total", "errors", "processed_emails"}.
            # The pipeline merges a step's return dict directly into state as top-level
            # keys - it does NOT nest it under a "result" key (GmailState has no such
            # key either). So final_state.get("result", {}) was always {}, which meant
            # this code always fell into the "rebuild from scratch" fallback below and
            # the detailed processed_emails list was silently discarded every run.
            if "processed_emails" in final_state or "scanned" in final_state:
                from .classify import _structured_cache
                pattern_stats = _structured_cache.get_stats()

                result = {
                    "status": final_state.get("status", "success"),
                    "scanned": final_state.get("scanned", len(classified)),
                    "marked_read": triage_result.get("marked_read", 0),
                    "receipts_saved": final_state.get("saved", len(final_state.get("receipt_paths", []))),
                    "expenses_total": final_state.get(
                        "total", final_state.get("expenses_result", {}).get("total_amount", 0)
                    ),
                    "processed_emails": final_state.get("processed_emails", []),
                    "classification_routing": final_state.get("classification_routing", {}),
                    "pattern_cache": {
                        "total_patterns": pattern_stats.get("total_patterns", 0),
                        "cache_hits_this_run": sum(
                            1 for c in classified if c.get("reason") == "structured_pattern_hit"
                        ),
                        "llm_calls_this_run": sum(final_state.get("classification_routing", {}).get(k, 0)
                                                  for k in ("llm_classification", "llm_extraction")),
                    },
                    "sender_cache": triage_result.get("sender_cache_stats", {}),
                    "sender_cache_hits_this_run": triage_result.get("cache_hits", 0),
                }
            else:
                # Collect node genuinely didn't run / produced nothing - safe generic fallback
                from .classify import _structured_cache
                pattern_stats = _structured_cache.get_stats()

                result = {
                    "status": "success",
                    "scanned": len(classified),
                    "marked_read": triage_result.get("marked_read", 0),
                    "receipts_saved": len(final_state.get("receipt_paths", [])),
                    "expenses_total": final_state.get("expenses_result", {}).get("total_amount", 0),
                    "processed_emails": [],
                    "classification_routing": final_state.get("classification_routing", {}),
                    "pattern_cache": {
                        "total_patterns": pattern_stats.get("total_patterns", 0),
                        "cache_hits_this_run": sum(
                            1 for c in classified if c.get("reason") == "structured_pattern_hit"
                        ),
                        "llm_calls_this_run": sum(final_state.get("classification_routing", {}).get(k, 0)
                                                  for k in ("llm_classification", "llm_extraction")),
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