from __future__ import annotations
# ai_agent/gmail/collect.py
"""Collect results and mark emails as processed."""

import logging
from datetime import datetime
from typing import Dict
from .state import GmailState
from .fetch import received_timestamp

logger = logging.getLogger(__name__)


def _raw_from(msg) -> str:
    try:
        from .safety import _header
        return (_header(msg, "From") or "")[:300] if msg is not None else ""
    except Exception:
        return ""


def _body_for_log(msg) -> str:
    try:
        from .helpers import get_email_body
        return get_email_body(msg, 2000) if msg is not None else ""
    except Exception:
        return ""


def collect_results(state: GmailState) -> Dict:
    """Collect and aggregate results from all nodes."""
    logger.info("gmail.collect › collecting results")
    
    classified = state.get("classified", [])
    generated = state.get("generated_receipts", [])
    errors = state.get("errors", [])
    
    # Calculate totals
    total_amount = sum(r.get("amount", 0) for r in generated)
    
    # Enrich details for each processed email to send to Telegram
    processed_emails = []
    for item in classified:
        sender = item.get("from") or item.get("sender") or "Unknown Sender"
        subject = item.get("subject") or "No Subject"
        category = item.get("category", "UNCLASSIFIED")
        action = item.get("action", "read").lower()
        reason = item.get("reason") or "No reason provided."
        amount = item.get("amount", 0.0)
        vendor = item.get("vendor", "")

        # Dynamic suggestion for what the user needs to do
        if action == "keep" or category in ["ACTION_REQUIRED", "PERSONAL", "BILL"] and amount == 0:
            todo = "⚠️ Action required: Review and respond manually (email left unread)."
        elif action == "generate" or amount > 0:
            todo = f"✅ Saved receipt: Auto-tracked expense of ${amount:.2f} from '{vendor}'."
        else:
            todo = "💤 No action required (classified as unimportant & auto-marked as read)."

        msg_obj = item.get("msg")
        received_ts = received_timestamp(msg_obj) if msg_obj is not None else 0.0
        received_str = datetime.fromtimestamp(received_ts).isoformat(timespec="minutes").replace("T", " ") if received_ts else ""

        processed_emails.append({
            "id": item.get("id"),
            "received": received_str,      # when the email was sent (local time), for display
            "received_ts": received_ts,     # epoch, used for sorting
            "account": item.get("account", ""),  # filled in by GmailAccountManager (which mailbox this came from)
            "sender": sender,
            "subject": subject,
            "category": category,
            "action": action.upper(),  # READ, KEEP, GENERATE
            "reason": reason,
            "todo": todo,
            "amount": amount,
            "vendor": vendor,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            # Used by the decision log so a later correction can become a rule.
            "primary_category": item.get("primary_category") or category.upper(),
            "confidence": item.get("confidence"),
            "date": item.get("date", ""),
            "needs_review": bool(item.get("needs_review")),
            "review_reason": item.get("review_reason", ""),
            "raw_from": _raw_from(msg_obj),
            "body": _body_for_log(msg_obj),
        })

    # Newest first. Stable sort: ties keep the order fetch.py produced (date, then UID).
    processed_emails.sort(key=lambda e: e.get("received_ts", 0.0), reverse=True)

    result = {
        "status": "success" if not errors else "partial",
        "scanned": len(classified),
        "saved": len(generated),
        "total": total_amount,
        "errors": len(errors),
        "processed_emails": processed_emails,  # Passed up to manager
    }
    
    logger.info(f"Results: scanned={result['scanned']}, saved={result['saved']}, total=${result['total']:.2f}")

    return result