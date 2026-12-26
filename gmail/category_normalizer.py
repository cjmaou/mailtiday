from __future__ import annotations

"""Normalize model category names using only the loaded YAML policy."""

import difflib
import re
from typing import Tuple

from .category_config import CategoryConfig, get_category_config


def _clean(name: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", str(name or "").upper()).strip("_")


def normalize_category(raw: str, config: CategoryConfig | None = None) -> Tuple[str, str]:
    """Return (category, how): legacy | alias | exact | keyword | fuzzy | fallback."""
    config = config if config is not None else get_category_config()
    cleaned = _clean(raw)
    if not cleaned:
        known = set(config.get_categories())
        if "NEEDS_REVIEW" in known:
            return "NEEDS_REVIEW", "fallback"
        if "OTHER" in known:
            return "OTHER", "fallback"
        return "NEEDS_REVIEW", "fallback"

    for mappings, how in (
        (config.get_legacy_category_mappings(), "legacy"),
        (config.get_category_aliases(), "alias"),
    ):
        if cleaned in mappings:
            return mappings[cleaned], how

    known = set(config.get_categories())
    if cleaned in known:
        return cleaned, "exact"

    tokens = set(cleaned.split("_"))
    for rule in config.get_category_keyword_rules():
        if tokens.intersection(rule["keywords"]):
            return rule["category"], "keyword"

    close = difflib.get_close_matches(cleaned, sorted(known), n=1, cutoff=0.84)
    if close:
        return close[0], "fuzzy"
    if "NEEDS_REVIEW" in known:
        return "NEEDS_REVIEW", "fallback"
    if "OTHER" in known:
        return "OTHER", "fallback"
    return "NEEDS_REVIEW", "fallback"
