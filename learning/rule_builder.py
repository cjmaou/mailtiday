from __future__ import annotations
# ai_agent/learning/rule_builder.py
"""
Turns "here's an email, it's category X, action Y" (as taught by a user via
the Learning UI) into a stored, matchable rule.

Input is expected to already be scrubbed (see the earlier scrub_gmail.py
tool) — this module doesn't do any PII stripping itself, it just builds a
matching signature from whatever text it's given.

Accepts either:
  - a dict shaped like scrub_gmail.py's JSONL output
    ({"headers": {...}, "body_text": "...", ...}), or
  - plain sender / subject / body strings, for callers that already parsed
    the email themselves (e.g. the Learning UI backend).
"""

import logging
import re
from typing import Any, Dict, List, Optional

from .user_rule_store import UserRuleStore, get_user_rule_store, hash_email_for_audit

logger = logging.getLogger(__name__)

_PLACEHOLDER = "\uE000"  # private-use codepoint, won't collide with real text


def templatize_subject(subject: str) -> str:
    """
    Turn a specific subject line into a reusable regex by generalizing the
    parts most likely to vary between emails from the same source (numbers:
    order IDs, dates, amounts) while keeping the rest literal.

    "Your order #48213 has shipped" -> r"Your\\ order\\ \\#\\d+\\ has\\ shipped"
    """
    if not subject:
        return ""
    tokened = re.sub(r"\d+", _PLACEHOLDER, subject)
    escaped = re.escape(tokened)
    pattern = escaped.replace(re.escape(_PLACEHOLDER), r"\d+")
    return pattern


def extract_keywords(subject: str, body: str, max_keywords: int = 6) -> List[str]:
    """
    Very light keyword extraction as a fallback signal for keyword-based
    matching: the handful of longer, non-generic words in the subject line.
    This is deliberately simple — it's a fallback signal, not the primary
    match (sender + subject pattern carries most of the weight).
    """
    stopwords = {
        "the", "and", "for", "your", "you", "this", "that", "with", "from",
        "has", "have", "was", "were", "are", "will", "just", "about", "into",
    }
    words = re.findall(r"[A-Za-z]{4,}", subject or "")
    keywords = []
    for w in words:
        lw = w.lower()
        if lw in stopwords or lw in keywords:
            continue
        keywords.append(lw)
        if len(keywords) >= max_keywords:
            break
    return keywords


def _extract_sender_subject_body(source: Any) -> (str, str, str):
    """Normalise the various shapes callers might pass in."""
    if isinstance(source, dict) and "headers" in source:
        headers = source.get("headers", {})
        sender = headers.get("From", "") or headers.get("from", "")
        subject = headers.get("Subject", "") or headers.get("subject", "")
        body = source.get("body_text", "") or source.get("body", "")
        return sender, subject, body
    raise ValueError(
        "Expected a dict with 'headers'/'body_text' (scrub_gmail.py shape). "
        "If you already have sender/subject/body as plain strings, call "
        "build_rule(...) directly instead of build_rule_from_record(...)."
    )


def build_rule(
    sender: str,
    subject: str,
    body: str,
    category: str,
    action: str,
    match_scope: str = "exact_sender",
    include_subject_pattern: bool = True,
    notes: str = "",
    store: Optional[UserRuleStore] = None,
) -> str:
    """
    Build and persist a rule from already-parsed sender/subject/body strings.

    match_scope:
      - "exact_sender"       — match this exact address only (default, safest)
      - "sender_domain"      — match any address at this sender's domain
      - "sender_and_subject" — exact sender AND the subject template must match

    Returns the new (or updated) rule_id.
    """
    store = store or get_user_rule_store()

    subject_pattern = None
    if include_subject_pattern or match_scope == "sender_and_subject":
        subject_pattern = templatize_subject(subject)

    keywords = extract_keywords(subject, body)
    audit_hash = hash_email_for_audit(sender, subject, body)

    effective_scope = match_scope
    if match_scope == "sender_and_subject":
        effective_scope = "exact_sender"  # subject_pattern presence does the rest
    elif match_scope not in ("exact_sender", "sender_domain"):
        logger.warning(f"Unknown match_scope '{match_scope}', defaulting to exact_sender")
        effective_scope = "exact_sender"

    # For pure sender/domain scopes without an explicit subject requirement,
    # don't attach a subject_pattern — it would over-narrow the rule.
    if match_scope in ("exact_sender", "sender_domain") and not include_subject_pattern:
        subject_pattern = None

    rule_id = store.add_rule(
        sender_pattern=sender,
        category=category,
        action=action,
        match_scope=effective_scope,
        subject_pattern=subject_pattern,
        keywords=keywords,
        source_email_hash=audit_hash,
        notes=notes,
    )
    logger.info(
        f"✅ Rule {rule_id} built: scope={effective_scope}, "
        f"subject_pattern={'yes' if subject_pattern else 'no'}, category={category}, action={action}"
    )
    return rule_id


def build_rule_from_record(
    record: Dict[str, Any],
    category: str,
    action: str,
    match_scope: str = "exact_sender",
    include_subject_pattern: bool = True,
    notes: str = "",
    store: Optional[UserRuleStore] = None,
) -> str:
    """Convenience wrapper for scrub_gmail.py-shaped JSONL records."""
    sender, subject, body = _extract_sender_subject_body(record)
    return build_rule(
        sender=sender,
        subject=subject,
        body=body,
        category=category,
        action=action,
        match_scope=match_scope,
        include_subject_pattern=include_subject_pattern,
        notes=notes,
        store=store,
    )
