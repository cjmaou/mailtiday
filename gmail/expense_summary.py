from __future__ import annotations
# ai_agent/gmail/expense_summary.py
"""
Builds a month + category expense summary from the receipt JSON files
that generate.py already writes to settings.receipts_dir. There's no
separate expenses_agent in this Gmail-only orchestrator, so receipts
already on disk are the source of truth for "what did I spend."

Receipt shape (from generate.py's _generate_receipt):
    {
        "receiptNumber": "...", "type": "PURCHASE", "vendor": "...",
        "date": "YYYY-MM-DD", "amount": 12.34, "card": "****1234",
        "description": "...", "metadata": {...}
    }

Category isn't in that schema (only configured receipt categories generate
receipts today, so every receipt would nominally be the same category) —
grouping "by category" here means by a vendor -> category mapping
instead, since vendor is the one piece of real signal every receipt has.

Defaults are a small built-in keyword map; ~/.gmail_agent/cache/
vendor_categories.json (if present) is merged on top so it's user-editable
without a code change — same spirit as the user_rules.json in learning/,
though intentionally kept as a separate, simpler file since this maps
vendor -> spending category, not sender -> classification action.
"""

import json
import logging
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_DEFAULT_VENDOR_CATEGORIES = {
    "netflix": "Streaming & Subscriptions",
    "spotify": "Streaming & Subscriptions",
    "disney": "Streaming & Subscriptions",
    "hulu": "Streaming & Subscriptions",
    "youtube": "Streaming & Subscriptions",
    "apple": "Streaming & Subscriptions",
    "amazon prime": "Streaming & Subscriptions",
    "amazon": "Shopping",
    "walmart": "Shopping",
    "target": "Shopping",
    "costco": "Shopping",
    "uber eats": "Food & Dining",
    "doordash": "Food & Dining",
    "skipthedishes": "Food & Dining",
    "starbucks": "Food & Dining",
    "uber": "Transport",
    "lyft": "Transport",
    "shell": "Transport",
    "petro": "Transport",
    "hydro": "Utilities",
    "telus": "Utilities",
    "rogers": "Utilities",
    "bell": "Utilities",
    "enbridge": "Utilities",
}


def _load_vendor_category_overrides() -> Dict[str, str]:
    override_path = Path.home() / ".gmail_agent" / "cache" / "vendor_categories.json"
    if not override_path.exists():
        return {}
    try:
        with open(override_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {str(k).lower(): str(v) for k, v in data.items()}
    except Exception as e:
        logger.warning(f"Could not load vendor_categories.json overrides: {e}")
        return {}


def categorize_vendor(vendor: str) -> str:
    """Map a vendor name to a spending category via keyword match."""
    if not vendor:
        return "Uncategorized"
    vendor_lc = vendor.lower()

    overrides = _load_vendor_category_overrides()
    for keyword, category in overrides.items():
        if keyword in vendor_lc:
            return category

    for keyword, category in _DEFAULT_VENDOR_CATEGORIES.items():
        if keyword in vendor_lc:
            return category

    return "Other"


def _month_key(date_str: str) -> str:
    """'2026-06-15' -> '2026-06'. Falls back to 'unknown' on bad dates."""
    if not date_str:
        return "unknown"
    try:
        return datetime.strptime(date_str[:10], "%Y-%m-%d").strftime("%Y-%m")
    except ValueError:
        return "unknown"


def load_receipts(receipts_dir: Path) -> List[Dict[str, Any]]:
    receipts_dir = Path(receipts_dir)
    if not receipts_dir.exists():
        return []
    receipts = []
    for path in receipts_dir.glob("*.json"):
        try:
            with open(path, "r", encoding="utf-8") as f:
                receipts.append(json.load(f))
        except Exception as e:
            logger.warning(f"Skipping unreadable receipt {path}: {e}")
    return receipts


def build_summary(receipts_dir: Path, months_back: Optional[int] = None) -> Dict[str, Any]:
    """
    Returns:
        {
          "total": float,
          "receipt_count": int,
          "by_month": {"2026-06": 123.45, ...},          # sorted desc
          "by_category": {"Streaming & Subscriptions": 45.99, ...},  # sorted desc
          "by_month_category": {"2026-06": {"Streaming & Subscriptions": 15.99, ...}},
        }

    months_back, if given, only includes the most recent N distinct
    calendar months present in the data (not a rolling 30-day window).
    """
    receipts = load_receipts(receipts_dir)

    by_month = defaultdict(float)
    by_category = defaultdict(float)
    by_month_category = defaultdict(lambda: defaultdict(float))
    total = 0.0

    for r in receipts:
        amount = float(r.get("amount", 0) or 0)
        if amount <= 0:
            continue
        vendor = r.get("vendor", "") or ""
        month = _month_key(r.get("date", ""))
        category = categorize_vendor(vendor)

        total += amount
        by_month[month] += amount
        by_category[category] += amount
        by_month_category[month][category] += amount

    if months_back:
        recent_months = sorted((m for m in by_month if m != "unknown"), reverse=True)[:months_back]
        recent_months_set = set(recent_months)
        by_month = {m: v for m, v in by_month.items() if m in recent_months_set}
        by_month_category = {m: v for m, v in by_month_category.items() if m in recent_months_set}
        # Recompute totals/category totals restricted to the kept months
        total = sum(by_month.values())
        by_category = defaultdict(float)
        for cats in by_month_category.values():
            for cat, amt in cats.items():
                by_category[cat] += amt

    return {
        "total": round(total, 2),
        "receipt_count": len(receipts),
        "by_month": dict(sorted(by_month.items(), reverse=True)),
        "by_category": dict(sorted(by_category.items(), key=lambda kv: -kv[1])),
        "by_month_category": {
            m: dict(sorted(cats.items(), key=lambda kv: -kv[1]))
            for m, cats in sorted(by_month_category.items(), reverse=True)
        },
    }


def format_for_telegram(summary: Dict[str, Any], months: int = 3) -> str:
    """Markdown-formatted summary, most recent `months` shown in detail."""
    if summary["receipt_count"] == 0:
        return "📊 *Expense Summary*\n\nNo receipts found yet."

    lines = [
        "📊 *Expense Summary*",
        f"💰 Total: ${summary['total']:.2f} across {summary['receipt_count']} receipt(s)\n",
    ]

    lines.append("*By category:*")
    for cat, amt in summary["by_category"].items():
        lines.append(f"  • {cat}: ${amt:.2f}")

    lines.append("\n*By month:*")
    shown = 0
    for month, cats in summary["by_month_category"].items():
        if shown >= months:
            break
        month_total = summary["by_month"].get(month, 0.0)
        label = month if month != "unknown" else "Unknown date"
        lines.append(f"\n*{label}* — ${month_total:.2f}")
        for cat, amt in cats.items():
            lines.append(f"    • {cat}: ${amt:.2f}")
        shown += 1

    remaining_months = len(summary["by_month"]) - shown
    if remaining_months > 0:
        lines.append(f"\n_...and {remaining_months} earlier month(s). Use /expense_report_all for the full history._")

    return "\n".join(lines)