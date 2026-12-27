from __future__ import annotations
# gmail/promo_guard.py
"""
Guard against promotional mail being auto-processed as a purchase (GENERATE).

A receipt-generating category verdict normally ends in a receipt and mark-as-read with no human review. Marketing
mail that merely mentions a price ("$5 holiday drinks") must not take that path.
"""

import re
from email.utils import parseaddr
from typing import Any
from .safety import _header

_RECEIPT_CUES = re.compile(
    r"\b(receipt|order\s*(?:#|no\.?|number|confirmation)|invoice|total\s*(?:charged|paid|amount|:\s*\$?\s*\d)|"
    r"amount\s*(?:paid|charged)|payment\s*(?:received|confirmation|of)|thank you for your (?:purchase|order|payment)|"
    r"card ending|transaction (?:id|date|number)|you (?:paid|were charged))\b",
    re.IGNORECASE,
)
_PROMO_CUES = re.compile(
    r"\b(\d{1,3}\s?%\s*off|limited[- ]time|special offer|exclusive offer|deals?|sale|save (?:up to )?\$?\d*|"
    r"free\b|rewards?|coupon|promo(?:tion|code)?|new (?:menu|flavou?rs?|arrivals?)|back at|shop now|order now|"
    r"view in (?:your )?browser|manage (?:your )?preferences)\b",
    re.IGNORECASE,
)
_UNSUBSCRIBE = re.compile(r"\bunsubscribe\b", re.IGNORECASE)
_PROMOTIONAL_SENDERS = {"starbucks@m.starbucks.com"}


def promo_reason(msg: Any, subject: str, body: str) -> str:
    """Return why this looks like marketing rather than a receipt, or '' when it does not."""
    subject = subject or ""
    body = body or ""
    if _RECEIPT_CUES.search(subject) or _RECEIPT_CUES.search(body):
        return ""
    bulk = bool(_header(msg, "List-Unsubscribe")) or _header(msg, "Precedence").lower() == "bulk" \
        or bool(_UNSUBSCRIBE.search(body))
    promo_hits = len(_PROMO_CUES.findall(subject + "\n" + body))
    if bulk and promo_hits >= 1:
        return f"bulk/unsubscribe mail with promotional wording and no receipt cues ({promo_hits} hit(s))"
    sender = parseaddr(_header(msg, "From"))[1].lower()
    if sender in _PROMOTIONAL_SENDERS and promo_hits >= 1:
        return f"promotional sender with promotional wording and no receipt cues ({promo_hits} hit(s))"
    if promo_hits >= 3:
        return f"promotional wording ({promo_hits} hits) and no receipt cues"
    return ""
