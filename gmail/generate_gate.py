"""Gate for "generate": human approval first, automatic afterwards only while every check holds.

Fails closed. Only a human review action may call approve() or reject().
"""
from __future__ import annotations

import email
import hashlib
import logging
import re
import time
from email.utils import parseaddr
from typing import Any, Dict, List

from learning.memory_store import MemoryStore

logger = logging.getLogger(__name__)

AUTHSERV_ID = "mx.google.com"
REQUIRED_APPROVALS = 1
TRUST_DAYS = 365
HARD_LIMIT = 500.0
RANGE_FACTOR = 2.0
PAYMENT_PLATFORMS = {"paypal.com", "paypal.ca", "stripe.com", "squareup.com", "square.com", "intuit.com", "wise.com", "shopify.com"}

_AMOUNT = re.compile(r"(?<![\d.,])(\$\s?)?(\d{1,3}(?:,\d{3})+|\d+)(\.\d{2})?(?![\d]|[.,]\d)")


def _headers(msg: Any, name: str) -> List[str]:
    """All values of a header, topmost first, for Message objects and both dict shapes."""
    if hasattr(msg, "get_all"):
        return [str(v) for v in msg.get_all(name, [])]
    if msg.get("raw"):
        return _headers(email.message_from_bytes(msg["raw"]), name)
    return [h.get("value", "") for h in msg.get("payload", {}).get("headers", []) if h.get("name", "").lower() == name.lower()]


def _sender(msg: Any) -> str:
    values = _headers(msg, "From")
    if len(values) != 1:
        return ""
    angle = re.search(r"<\s*([^<>\s]+@[^<>\s]+?)\s*>\s*$", values[0])
    address = (angle.group(1) if angle else parseaddr(values[0])[1]).lower()
    return address if address.count("@") == 1 else ""


def _dmarc_pass(msg: Any, domain: str) -> bool:
    values = _headers(msg, "Authentication-Results")
    if not values:
        return False
    parts = [p.strip().lower() for p in re.sub(r"\([^()]*\)", " ", values[0]).split(";")]
    if parts[0].split()[:1] != [AUTHSERV_ID]:
        return False
    for part in parts[1:]:
        if part.startswith("dmarc=pass"):
            found = re.search(r"\bheader\.from=([\w.-]+)", part)
            return bool(found) and found.group(1) == domain
    return False


def _amount_in_text(amount: float, text: str) -> bool:
    return any((dollar or cents) and abs(float(whole.replace(",", "") + cents) - amount) < 0.005 for dollar, whole, cents in _AMOUNT.findall(text))


def _is_platform(domain: str) -> bool:
    return any(domain == d or domain.endswith("." + d) for d in PAYMENT_PLATFORMS)


def _merchant(vendor: str) -> str:
    return " ".join(re.findall(r"\w+", (vendor or "").lower()))


class GenerateGate:
    def __init__(self, *, account_id: str = "profile"):
        self._memory = MemoryStore(account_id=account_id)

    def _key(self, item: Dict, sender: str) -> str:
        key = f"{sender}|{str(item.get('primary_category', '')).upper()}"
        if not _is_platform(sender.rpartition("@")[2]):
            return key
        merchant = _merchant(item.get("vendor", ""))
        return f"{key}|{merchant}" if merchant else ""

    @staticmethod
    def _duplicate_key(key: str, amount: float, item: Dict) -> str:
        return hashlib.sha256(f"{key}|{amount:.2f}|{item.get('date', '')}".encode()).hexdigest()

    def _problem(self, item: Dict, subject: str, body: str) -> str:
        msg = item["msg"]
        sender = _sender(msg)
        if not sender:
            return "sender cannot be read reliably"
        if not _dmarc_pass(msg, sender.rpartition("@")[2]):
            return "DMARC did not pass"
        amount = float(item.get("amount") or 0)
        text = f"{subject}\n{body}"
        if not 0 < amount <= HARD_LIMIT:
            return "amount missing or over the limit"
        if not _amount_in_text(amount, text):
            return "amount not found in the email"
        key = self._key(item, sender)
        if not key:
            return "payment platform with no merchant name"
        if _is_platform(sender.rpartition("@")[2]) and _merchant(item["vendor"]) not in _merchant(text):
            return "merchant not found in the email"
        trust = self._memory.read("trust").get(key)
        if not trust or trust["approvals"] < REQUIRED_APPROVALS:
            return "needs first-time approval"
        if time.time() - trust["last_used"] > TRUST_DAYS * 86400:
            return "trust expired"
        if amount > trust["max_amount"] * RANGE_FACTOR:
            return "amount unusually high for this sender"
        duplicate = self._duplicate_key(key, amount, item)
        with self._memory.edit("trust", "generated") as groups:
            seen = groups["generated"].get(duplicate)
            if seen and seen["id"] != item["id"]:
                return "possible duplicate expense"
            groups["generated"][duplicate] = {"id": item["id"]}
            groups["trust"][key]["last_used"] = time.time()
        return ""

    def apply(self, item: Dict, subject: str, body: str) -> Dict:
        """Downgrade unsafe generate actions to held items for review."""
        if str(item.get("action", "")).lower() != "generate":
            return item
        try:
            problem = self._problem(item, subject, body)
        except Exception:
            logger.exception("generate_gate failed; holding for review")
            problem = "gate error"
        if problem:
            note = f"generate_gate: {problem}"
            item.update(action="keep", importance="important", requires_action=True,
                        needs_review=True, review_reason=note,
                        reason=f"{note} | {item.get('reason', '')}")
            logger.debug("%s id=%s", note, str(item.get("id", ""))[:10])
        return item

    def approve(self, item: Dict) -> None:
        sender = _sender(item["msg"])
        key = self._key(item, sender) if sender else ""
        amount = float(item.get("amount") or 0)
        if not key or amount <= 0:
            return
        with self._memory.edit("trust", "generated") as groups:
            groups["generated"][self._duplicate_key(key, amount, item)] = {"id": item["id"]}
            old = groups["trust"].get(key, {"approvals": 0, "max_amount": 0.0, "ids": []})
            if item["id"] not in old["ids"]:
                old["approvals"] += 1
                old["ids"] = (old["ids"] + [item["id"]])[-10:]
            old["max_amount"] = max(old["max_amount"], amount)
            old["last_used"] = time.time()
            groups["trust"][key] = old

    def reject(self, item: Dict) -> None:
        sender = _sender(item["msg"])
        key = self._key(item, sender) if sender else ""
        if key:
            with self._memory.edit("trust") as groups:
                groups["trust"].pop(key, None)
