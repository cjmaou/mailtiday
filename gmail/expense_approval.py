"""Human decision on an expense held by generate_gate. Used by the review UI."""
from __future__ import annotations

from typing import Dict

from .generate_gate import GenerateGate
from .gmail_agent import GmailAPI


def held_reason(entry: Dict) -> str:
    """The gate's reason if this pending review entry is a held expense, else ''."""
    if not entry or entry.get("status", "pending") != "pending":
        return ""
    for field in ("review_reason", "reason"):
        text = str(entry.get(field) or "")
        if "generate_gate:" in text:
            return text.split("generate_gate:", 1)[1].split("|", 1)[0].strip()
    return ""


def _item(entry: Dict) -> Dict:
    return {
        "id": entry["message_id"],
        "msg": {"snippet": entry.get("body", ""), "payload": {"headers": [
            {"name": "From", "value": entry.get("raw_from", "")},
            {"name": "Subject", "value": entry.get("subject", "")},
        ]}},
        "primary_category": entry.get("primary_category", ""),
        "category": str(entry.get("primary_category", "")).lower(),
        "amount": float(entry.get("amount") or 0),
        "vendor": entry.get("vendor", ""),
        "date": entry.get("date", ""),
        "card_last4": entry.get("card_last4", "0000"),
        "reason": "human_approved",
    }


def approve_expense(entry: Dict, settings) -> None:
    """Write the expense first, then grant trust. Raises if nothing could be written."""
    item = _item(entry)
    writer = GmailAPI(settings, gmail_client=None)
    if not writer._write_expense_json(item, entry.get("raw_from") or entry.get("sender", "")):
        raise ValueError("no expense written (amount missing or file error)")
    GenerateGate().approve(item)


def reject_expense(entry: Dict) -> None:
    GenerateGate().reject(_item(entry))
