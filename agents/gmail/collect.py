# ai_agent/agents/gmail/collect.py
"""Collect and aggregate results from all nodes."""
import logging
from typing import Dict

from .state import GmailState

logger = logging.getLogger(__name__)


def collect_results(state: GmailState) -> Dict:
    """Collect final results summary."""
    classified = state.get("classified", [])
    expenses = state.get("expenses_result", {})
    receipt_paths = state.get("receipt_paths", [])
    
    download_count = sum(1 for c in classified if c.get("action") == "download")
    generate_count = sum(1 for c in classified if c.get("action") == "generate")
    archive_count = sum(1 for c in classified if c.get("action") == "archive")
    keep_count = sum(1 for c in classified if c.get("action") == "keep")
    
    result = {
        "status": "success",
        "scanned": len(classified),
        "receipts_saved": len(receipt_paths),
        "vendor_receipts": download_count,
        "bank_transactions": generate_count,
        "expenses_added": expenses.get("successful", 0) if expenses else 0,
        "expenses_total": expenses.get("total_amount", 0.0) if expenses else 0,
        "archived": archive_count,
        "kept": keep_count,
        "errors": state.get("errors", [])
    }
    
    logger.info(f"Results: scanned={result['scanned']}, saved={result['receipts_saved']}, total=${result['expenses_total']:.2f}")
    return {"result": result}