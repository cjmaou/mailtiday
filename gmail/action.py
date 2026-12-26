"""Single point for mailbox and expense actions.

This module owns mark-read, keep, receipt writes, and sender-cache updates.
Classification and extraction never mutate Gmail flags or files directly.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

from .cache_sender import SenderCache
from .generate_gate import GenerateGate
from .helpers import mark_email_read
from .safety import enforce_read_policy, evaluate_read

logger = logging.getLogger(__name__)


class EmailActionExecutor:
    """Execute the final decision for one or many classified messages."""

    def __init__(self, gmail_port: Any, receipts_dir: Path | None = None):
        self.gmail_port = gmail_port
        self.receipts_dir = Path(receipts_dir) if receipts_dir else None
        self.sender_cache = SenderCache()

    def write_receipt_json(self, item: Dict[str, Any], sender: str) -> Optional[Path]:
        """Write a JSON receipt for a generated purchase, if one has an amount."""
        amount = item.get("amount", 0) or 0
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            amount = 0.0
        if amount <= 0:
            return None
        if self.receipts_dir is None:
            return None

        self.receipts_dir.mkdir(parents=True, exist_ok=True)
        msg = item.get("msg", {})
        subject = ""
        try:
            headers = msg.get("payload", {}).get("headers", [])
            subject = next((h.get("value", "") for h in headers if h.get("name", "").lower() == "subject"), "")
        except Exception:
            pass

        receipt = {
            "schema_version": "1.0",
            "source": "email_receipt",
            "email_id": item.get("id", "unknown"),
            "sender": sender,
            "subject": subject,
            "extracted": {
                "vendor": item.get("vendor", "") or "",
                "amount": round(amount, 2),
                "date": item.get("date", "") or "",
                "card_last4": item.get("card_last4", "0000") or "0000",
                "currency": item.get("currency", "CAD") or "CAD",
                "category": item.get("primary_category") or item.get("category", ""),
            },
            "extraction_method": item.get("reason", "unknown"),
            "raw_body_snippet": str(msg.get("snippet", ""))[:500],
        }
        path = self.receipts_dir / f"email_{item.get('id', 'unknown')}.json"
        with path.open("w", encoding="utf-8") as handle:
            json.dump(receipt, handle, indent=2, ensure_ascii=False)
        item["receipt_saved"] = True
        item["receipt_status"] = "saved"
        return path

    def execute(self, classified: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
        marked_read = 0
        receipts_written = 0
        kept = 0
        cache_hits = 0
        errors = []

        for item in classified:
            msg_id = str(item.get("id", "") or "")
            msg = item.get("msg")

            enforce_read_policy(item)

            try:
                item = GenerateGate(account_id=item.get("account", "profile")).apply(
                    item,
                    str(item.get("subject", "")),
                    str(msg.get("snippet", "")) if isinstance(msg, dict) else "",
                )
            except Exception as error:
                logger.exception("Expense gate failed")
                item.update(action="keep", needs_review=True, requires_action=True,
                            review_reason="generate_gate: gate error")
                errors.append(str(error))

            action = str(item.get("action", "")).lower()
            category = str(item.get("primary_category") or item.get("category") or "").lower()
            sender = item.get("sender") or "unknown"

            if action == "generate":
                if item.get("receipt_saved") is not True and self.receipts_dir:
                    try:
                        written = self.write_receipt_json(item, sender)
                        if written:
                            receipts_written += 1
                    except Exception as error:
                        logger.exception("Receipt write failed")
                        item.update(action="keep", needs_review=True, requires_action=True,
                                    review_reason="receipt write failed")
                        errors.append(str(error))
                        action = "keep"

            if action == "keep":
                kept += 1
                continue

            if action == "read" or action == "generate":
                decision = evaluate_read(item)
                if not decision.allowed:
                    enforce_read_policy(item)
                    kept += 1
                    continue
                if not msg_id or msg_id == "unknown":
                    errors.append("invalid email id")
                    continue
                if mark_email_read(self.gmail_port, msg_id, msg=msg, item=item):
                    item["marked_read"] = True
                    marked_read += 1
                else:
                    item["marked_read"] = False

                if action == "read":
                    cached = self.sender_cache.get(sender)
                    if cached is not None:
                        cache_hits += 1
                    self.sender_cache.learn(sender, False, category)

        return {
            "status": "success",
            "marked_read": marked_read,
            "receipts_written": receipts_written,
            "kept_unread": kept,
            "cache_hits": cache_hits,
            "sender_cache_stats": self.sender_cache.stats(),
            "errors": errors,
        }


def create_action_node(gmail_port: Any, receipts_dir: Path | None = None):
    """Create the graph node that executes every final mailbox action."""
    executor = EmailActionExecutor(gmail_port, receipts_dir)

    def act(state: Dict[str, Any]) -> Dict[str, Any]:
        result = executor.execute(state.get("classified", []))
        logger.info(
            "gmail.action › marked_read=%s kept=%s receipts=%s",
            result["marked_read"],
            result["kept_unread"],
            result["receipts_written"],
        )
        return {
            "marked_read_count": result["marked_read"],
            "action_result": result,
        }

    return act
