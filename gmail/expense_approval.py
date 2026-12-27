"""Explicit human approval of a purchase from the review UI."""
from __future__ import annotations

import math
from pathlib import Path
from types import SimpleNamespace
from typing import Dict

from .generate import CategoryValidationHandler, TransactionContext, _resolve_transaction_date, find_saved_receipt
from .generate_gate import GenerateGate
from utils.license import get_license


def held_reason(entry: Dict) -> str:
    for field in ("review_reason", "reason"):
        text = str(entry.get(field) or "")
        if "generate_gate:" in text:
            return text.split("generate_gate:", 1)[1].split("|", 1)[0].strip()
    return ""


def _item(entry: Dict) -> Dict:
    return {
        "id": entry.get("source_message_id") or entry["message_id"],
        "account": entry.get("account_email") or "profile",
        "msg": {"snippet": entry.get("body", ""), "payload": {"headers": [
            {"name": "From", "value": entry.get("raw_from", "")},
            {"name": "Subject", "value": entry.get("subject", "")},
        ]}},
        "primary_category": entry.get("corrected_category") or entry.get("primary_category", ""),
        "extraction_method": "human_approved",
        "amount": entry.get("amount", 0), "vendor": entry.get("vendor", ""),
        "date": entry.get("date", ""), "card_last4": entry.get("card_last4", "0000"),
    }


def approve_expense(entry: Dict, settings) -> Dict:
    """Save one standard receipt, without modifying the original email."""
    if not get_license().allows("receipts"):
        raise ValueError("Expense generation requires a Pro license or eligible trial")
    item = _item(entry)
    if str(item["primary_category"]).upper() != "FINANCE_EXPENSE":
        raise ValueError("Only a purchase classified as FINANCE_EXPENSE can be approved")
    try:
        amount = float(item["amount"] or 0)
    except (ValueError, TypeError):
        amount = 0
    if not math.isfinite(amount) or amount <= 0:
        raise ValueError("Amount is missing or invalid; review the original email")
    if not str(item["vendor"] or "").strip():
        raise ValueError("Merchant is missing; review the original email")
    receipts_dir = Path(settings.receipts_dir)
    # Older releases could generate before the gate; never save that email twice.
    path = find_saved_receipt(receipts_dir, item["id"], item["account"])
    if path:
        return {"path": str(path), "already_saved": True, "date_fallback": False}
    if entry.get("receipt_saved"):
        raise ValueError("A receipt was previously saved but could not be located; check receipts before retrying")
    context = TransactionContext(item, SimpleNamespace(email=item["account"]), settings, None)
    context.email_id = item["id"]
    context.subject = entry.get("subject", "")
    context.vendor = str(item["vendor"]).strip()
    context.amount = amount
    context.date, fallback = _resolve_transaction_date(item["date"], item["msg"])
    context.card = str(item["card_last4"] or "0000")
    if len(context.card) != 4 or not context.card.isdigit():
        context.card = "0000"
    context.description = f"{context.vendor} — {context.subject}"
    if not CategoryValidationHandler()._generate_receipt(context):
        raise ValueError(context.skip_reason or "No receipt was saved")
    # Never teach trust from authentication failures or other unverified holds.
    trust_warning = ""
    if held_reason(entry) in {"needs first-time approval", "trust expired", "amount unusually high for this sender"}:
        try:
            GenerateGate(account_id=item["account"]).approve(item)
        except Exception:
            trust_warning = "Receipt saved, but sender trust could not be updated."
    return {"path": context.receipt_path, "already_saved": False,
            "date_fallback": fallback, "trust_warning": trust_warning}