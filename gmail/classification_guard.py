"""Conservative, content-based corrections for frequently confused messages."""
import re
from email.utils import parseaddr

from .promo_guard import promo_reason
from .safety import government_sender_reason

_MUNICIPAL_COLLECTION = re.compile(
    r"\b(?:garbage|recycling|compost|waste|(?:green|blue|black)\s+cart|cart\s+collection)\b",
    re.I,
)
_INVESTMENT = re.compile(
    r"\b(?:stocks?|shares?|securities|brokerage|investment|portfolio|holdings|"
    r"trades?|trading|market\s+alert|price\s+alert|options?|etfs?|mutual\s+funds?)\b",
    re.I,
)
_SCHWAB_ECONFIRM = re.compile(r"\be[\s-]?confirms?\b", re.I)
_OTHER_BROKERAGE = re.compile(
    r"\b(?:fraud|security|suspicious|password|verification|statement|dividend|distribution|"
    r"tax|payment\s+due|invoice|receipt|card\s+purchase)\b",
    re.I,
)
_SECURITY_WARNING = re.compile(
    r"\b(?:fraud|suspicious\s+(?:activity|transaction|sign.?in)|security\s+alert|"
    r"reset\s+your\s+password|verify\s+your\s+identity)\b", re.I,
)


def municipal_collection_reason(sender: str, subject: str, body: str) -> str:
    if government_sender_reason(sender) and _MUNICIPAL_COLLECTION.search(subject + "\n" + body):
        return "municipal collection service notice"
    return ""


def corrected_category(msg, sender: str, subject: str, body: str, category: str):
    """Correct only finance misclassifications with affirmative evidence.

    Explicit user rules are handled separately and remain authoritative.
    """
    if category not in {"FINANCE_EXPENSE", "FINANCE_ALERT", "FINANCE_STATEMENT", "FINANCE_INVESTMENT"}:
        return category, ""
    address = parseaddr(sender)[1].lower()
    domain = address.rpartition("@")[2]
    if _SECURITY_WARNING.search(subject + "\n" + body):
        return category, ""
    # Security notices, statements and distributions need their own categories.
    if (domain == "schwab.com" or domain.endswith(".schwab.com")):
        text = subject + "\n" + body
        if (_SCHWAB_ECONFIRM.search(subject) or _INVESTMENT.search(text)) and not _OTHER_BROKERAGE.search(subject):
            return "FINANCE_INVESTMENT", "brokerage investment activity or market alert"
    if _OTHER_BROKERAGE.search(subject):
        return category, ""
    promo = promo_reason(msg, subject, body)
    if promo:
        return "MARKETING", f"promotional message: {promo}"
    return category, ""