# ai_agent/gmail/collect.py
"""Collect results and mark emails as processed."""

import logging
from typing import Dict

from .state import GmailState
from .processed_tracker import get_processed_tracker

logger = logging.getLogger(__name__)


def collect_results(state: GmailState) -> Dict:
    """Collect and aggregate results from all nodes."""
    logger.info("gmail.collect › collecting results")
    
    classified = state.get("classified", [])
    generated = state.get("generated_receipts", [])
    errors = state.get("errors", [])
    
    # Calculate totals
    total_amount = sum(r.get("amount", 0) for r in generated)
    
    result = {
        "status": "success" if not errors else "partial",
        "scanned": len(classified),
        "saved": len(generated),
        "total": total_amount,
        "errors": len(errors),
    }
    
    logger.info(f"Results: scanned={result['scanned']}, saved={result['saved']}, total=${result['total']:.2f}")
    
    # ✅ Mark all processed emails as processed
    tracker = get_processed_tracker()
    email_ids = []
    for item in classified:
        msg_id = item.get("id", "")
        if msg_id:
            email_ids.append(msg_id)
    
    if email_ids:
        tracker.mark_processed_batch(email_ids)
        logger.info(f"📋 Marked {len(email_ids)} emails as processed")
    
    # Also track emails that were marked as read
    for item in classified:
        if item.get("action") == "read" and item.get("id"):
            tracker.mark_processed(item["id"])
    
    return {"result": result}