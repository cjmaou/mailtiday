from __future__ import annotations
# gmail/category_normalizer.py
"""
Map whatever category string the LLM returns onto a category that actually exists.

Why: bank-specific prompts (templates 100-700) only list fields to extract, not categories, so the
LLM invents names ("Transaction Alert"). An unknown category silently becomes action=keep, skips the
FINANCE_TRANSACTION extraction, and gets LEARNED by prompt_learner (td.com: TRANSACTION ALERT x75).

normalize_category() runs right after the LLM answer, so every later step - action lookup, receipt
generation, learning, review - only ever sees real category names.

Order: exact match (after cleaning case/spaces/hyphens) -> alias -> keyword rules -> close spelling
-> OTHER.
"""

import difflib
import logging
import re
from typing import Iterable, Optional, Set, Tuple

logger = logging.getLogger(__name__)

# Mirrors config/categories.yaml. Used when the runtime config cannot list its own categories, and so
# that a category added to the YAML is recognised even before categories.enc is rebuilt.
BUILTIN_CATEGORIES = (
    "FINANCE_TRANSACTION", "FINANCE_STATEMENT", "FINANCE_BILL_DUE", "FINANCE_TAX",
    "FINANCE_INVESTMENT_ALERT",
    "ACCOUNT_SECURITY", "URGENT_ACTION_REQUIRED", "ORDER_CONFIRMATION", "SHIPPING_UPDATE", "RETURNS_REFUNDS",
    "TRAVEL_BOOKING", "TRAVEL_STATUS", "PERSONAL", "WORK_IMPORTANT", "WORK_NOTIFICATION", "JOB",
    "MARKETING", "SOCIAL_MEDIA", "NEWS_DIGESTS", "REFERENCE_ARCHIVE", "HOME_SERVICES",
    "STREAMING_SUBSCRIPTIONS", "SOFTWARE_SUBSCRIPTIONS", "HEALTHCARE", "GOVERNMENT", "GOVERNMENT_LEGAL",
    "OTHER", "SPAM_LOW_VALUE",
)

# Whole-name aliases (cleaned form -> category)
_ALIASES = {
    "TRANSACTION": "FINANCE_TRANSACTION", "BANK_TRANSACTION": "FINANCE_TRANSACTION",
    "PURCHASE": "FINANCE_TRANSACTION", "PAYMENT": "FINANCE_TRANSACTION",
    "STATEMENT": "FINANCE_STATEMENT", "BILL": "FINANCE_BILL_DUE", "TAX": "FINANCE_TAX",
    "INVESTMENT": "FINANCE_INVESTMENT_ALERT", "SECURITY": "ACCOUNT_SECURITY", "SECURITY_ALERT": "ACCOUNT_SECURITY",
    "SHIPPING": "SHIPPING_UPDATE", "DELIVERY": "SHIPPING_UPDATE", "ORDER": "ORDER_CONFIRMATION",
    "REFUND": "RETURNS_REFUNDS", "PROMOTION": "MARKETING", "PROMOTIONAL": "MARKETING", "NEWSLETTER": "NEWS_DIGESTS",
    "NEWS": "NEWS_DIGESTS", "SOCIAL": "SOCIAL_MEDIA", "SPAM": "SPAM_LOW_VALUE", "HEALTH": "HEALTHCARE",
    "GOVT": "GOVERNMENT", "LEGAL": "GOVERNMENT_LEGAL", "TRAVEL": "TRAVEL_BOOKING", "WORK": "WORK_NOTIFICATION",
    "UNCATEGORIZED": "OTHER", "UNKNOWN": "OTHER", "GENERAL": "OTHER",
}

# Token rules, checked in order; a rule fires when ANY of its tokens is a whole word of the name.
# Order matters: more specific meanings come before the generic money words.
_KEYWORD_RULES: Tuple[Tuple[Tuple[str, ...], str], ...] = (
    (("LEGAL", "COURT", "REGULATORY", "LICENSE", "LICENCE"), "GOVERNMENT_LEGAL"),
    (("GOVERNMENT", "GOVT", "GOV", "MINISTRY", "FEDERAL", "PROVINCIAL", "MUNICIPAL"), "GOVERNMENT"),
    (("SECURITY", "PASSWORD", "VERIFICATION", "2FA", "LOGIN", "FRAUD", "AUTHENTICATION"), "ACCOUNT_SECURITY"),
    (("INVESTMENT", "BROKERAGE", "TRADE", "DIVIDEND", "IPO", "SECURITIES"), "FINANCE_INVESTMENT_ALERT"),
    (("STATEMENT", "STATEMENTS"), "FINANCE_STATEMENT"),
    (("BILL", "BILLING", "DUE", "INVOICE"), "FINANCE_BILL_DUE"),
    (("TAX", "TAXES"), "FINANCE_TAX"),
    (("SHIPPING", "SHIPMENT", "SHIPPED", "DELIVERY", "DELIVERED", "TRACKING", "PACKAGE", "PARCEL"), "SHIPPING_UPDATE"),
    (("REFUND", "REFUNDS", "RETURN", "RETURNS"), "RETURNS_REFUNDS"),
    (("ORDER", "ORDERS"), "ORDER_CONFIRMATION"),
    (("TRANSACTION", "TRANSACTIONS", "PURCHASE", "CHARGE", "DEBIT", "CREDIT", "PAYMENT", "ACH",
      "WITHDRAWAL", "DEPOSIT"), "FINANCE_TRANSACTION"),
    (("PROMOTION", "PROMOTIONAL", "PROMO", "ADVERTISING", "ADS", "OFFER", "OFFERS", "SALE", "DEAL", "DEALS",
      "MARKETING"), "MARKETING"),
    (("NEWSLETTER", "NEWS", "DIGEST"), "NEWS_DIGESTS"),
    (("SOCIAL",), "SOCIAL_MEDIA"),
    (("JOB", "JOBS", "CAREER", "RECRUITING", "INTERVIEW"), "JOB"),
    (("HEALTH", "HEALTHCARE", "MEDICAL"), "HEALTHCARE"),
    (("TRAVEL", "FLIGHT", "HOTEL", "BOOKING"), "TRAVEL_BOOKING"),
    (("SPAM",), "SPAM_LOW_VALUE"),
    (("PERSONAL",), "PERSONAL"),
)


def _clean(name: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", str(name or "").upper()).strip("_")


def _known_names(config=None) -> Set[str]:
    """Categories that exist: the built-in list plus anything the runtime config can enumerate."""
    names: Set[str] = set(BUILTIN_CATEGORIES)
    if config is not None:
        for attr in ("get_category_names", "get_all_category_names", "list_categories", "get_all_categories",
                     "categories", "_categories"):
            try:
                found = getattr(config, attr)
                found = found() if callable(found) else found
                if isinstance(found, dict):
                    found = found.keys()
                if isinstance(found, Iterable) and not isinstance(found, (str, bytes)):
                    names.update(_clean(n) for n in found if n)
            except Exception:
                continue
    return names


def _config_knows(name: str, config) -> bool:
    try:
        return config is not None and config.get_category(name) is not None
    except Exception:
        return False


def normalize_category(raw: str, config=None) -> Tuple[str, str]:
    """Return (category, how) where how is exact | alias | keyword | fuzzy | fallback."""
    cleaned = _clean(raw)
    if not cleaned:
        return "OTHER", "fallback"

    known = _known_names(config)
    if cleaned in known or _config_knows(cleaned, config):
        return cleaned, "exact"
    if cleaned in _ALIASES:
        return _ALIASES[cleaned], "alias"

    tokens = set(cleaned.split("_"))
    for keywords, target in _KEYWORD_RULES:
        if tokens.intersection(keywords):
            return target, "keyword"

    close: Optional[list] = difflib.get_close_matches(cleaned, sorted(known), n=1, cutoff=0.84)
    if close:
        return close[0], "fuzzy"
    return "OTHER", "fallback"
