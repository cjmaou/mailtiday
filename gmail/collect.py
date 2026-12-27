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

        marked_read = item.get("marked_read") is True
        receipt_saved = item.get("receipt_saved")
        receipt_status = item.get("receipt_status", "")
        read_status = "marked read" if marked_read else "read status not confirmed"
        if receipt_saved is True:
            todo = f"✅ Receipt saved: ${amount:.2f} from '{vendor}'; {read_status}."
        elif action == "generate":
            todo = f"⚠️ Receipt not confirmed: {receipt_status or 'no saved receipt recorded'}; {read_status}."
        elif action == "keep":
            todo = "⚠️ Review manually; read status not changed by this step."
        else:
            todo = f"💤 No action required; {read_status}."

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
            "marked_read": True if marked_read else None,
            "read_status": read_status,
            "receipt_saved": receipt_saved,
            "receipt_status": receipt_status,
            "reason": reason,
            "todo": todo,
            "amount": amount,
            "vendor": vendor,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            # Used by the decision log so a later correction can become a rule.
            "primary_category": item.get("primary_category") or category.upper(),
            "confidence": item.get("confidence"),
            "date": item.get("date", ""),
            "card_last4": item.get("card_last4", "0000"),
            "currency": item.get("currency", ""),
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