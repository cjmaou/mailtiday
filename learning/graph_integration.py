from __future__ import annotations
# ai_agent/learning/graph_integration.py
"""
Adapter between UserRuleStore and the existing classify graph.

I don't have classify.py / graph.py / state.py / helpers.py in front of me,
so this file exposes one small, dependency-light function you can call from
wherever classify.py currently checks the structured PatternCache
(cache_pattern.py) — user rules should be checked FIRST, since a human
saying "this is X" should always outrank an auto-learned pattern or an
LLM guess.

Expected wiring (adjust names to match your actual classify.py):

    from learning.graph_integration import check_user_rules

    def classify_email(item, ...):
        sender = get_header(item["msg"], "From")
        subject = get_header(item["msg"], "Subject")
        body = get_email_body(item["msg"], ...)

        user_hit = check_user_rules(sender, subject, body)
        if user_hit:
            item["primary_category"] = user_hit["category"]
            item["action"] = user_hit["action"]
            item["reason"] = user_hit["reason"]
            return item  # skip PatternCache / SenderCache / LLM entirely

        # ... existing PatternCache / SenderCache / LLM fallback unchanged ...

This keeps category_config.py, generate.py, and everything downstream
completely unchanged — a user-rule hit produces the exact same
{"primary_category", "action"} shape the LLM path already produces.
"""

import logging
from typing import Any, Dict, Optional

from .user_rule_store import get_user_rule_store

logger = logging.getLogger(__name__)


def check_user_rules(sender: str, subject: str, body: str, raw_sender: str = "") -> Optional[Dict[str, Any]]:
    """
    Returns {"category": ..., "action": ..., "reason": "user_rule_hit",
    "confidence": ..., "rule_id": ...} if a user rule matches, else None.

    `raw_sender` is the raw From header (real address/domain). Optional for backward
    compatibility, but passing it lets rules match on the true sender address.
    """
    store = get_user_rule_store()
    match = store.match(sender=sender, subject=subject, body=body, raw_sender=raw_sender)
    if match is None:
        return None

    logger.debug(
        f"👤 User rule hit ({match.confidence}): {sender} → "
        f"{match.category}/{match.action} [rule={match.rule_id}]"
    )
    return {
        "category": match.category,
        "action": match.action,
        "reason": "user_rule_hit",
        "confidence": match.confidence,
        "rule_id": match.rule_id,
    }