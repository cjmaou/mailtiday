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

from .user_rule_store import (
    UserRuleStore,
    get_user_rule_store,
    hash_email_for_audit,
    subject_tokens as _subject_tokens,
    body_keywords as _body_keywords,
    _base_domain,
    _domain_of,
    _normalise_sender,
)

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
    raw_sender: str = "",
    learn_from_correction: bool = False,
) -> str:
    """
    Build and persist a rule from already-parsed sender/subject/body strings.

    The rule remembers WHO (real address from `raw_sender` when given, plus the
    classifier's display-name `sender` as an alias), the stable WORDS of the subject
    (numbers/dates dropped) and a few distinctive BODY keywords. At match time the sender
    must fit AND the subject or body must resemble what was taught, so the rule
    generalises to "November statement" after being taught on "October statement" without
    swallowing everything else the same sender sends.

    match_scope:
      - "exact_sender"  - this address (default); a different address on the same
                          non-generic domain also matches if subject AND body agree
      - "sender_domain" - any address at this sender's domain

    Returns the new (or updated) rule_id.
    """
    store = store or get_user_rule_store()

    if match_scope not in ("exact_sender", "sender_domain", "sender_and_subject"):
        logger.warning(f"Unknown match_scope '{match_scope}', defaulting to exact_sender")
        match_scope = "exact_sender"
    effective_scope = "exact_sender" if match_scope == "sender_and_subject" else match_scope

    primary_sender = raw_sender or sender
    alias = sender if (raw_sender and sender and sender != raw_sender) else None

    subject_pattern = templatize_subject(subject) if include_subject_pattern else None
    tokens = _subject_tokens(subject)
    # The sender is already matched separately, so its own brand ("northbank") is a wasted keyword slot
    brand = {_base_domain(_domain_of(_normalise_sender(primary_sender))).split(".")[0]}
    brand.update(re.findall(r"[^\W\d_]{3,}", (alias or sender or "").lower()))
    bkw = _body_keywords(body, max_keywords=8, exclude=list(tokens) + sorted(b for b in brand if b))
    audit_hash = hash_email_for_audit(primary_sender, subject, body)

    rule_id = store.add_rule(
        sender_pattern=primary_sender,
        category=category,
        action=action,
        match_scope=effective_scope,
        subject_pattern=subject_pattern,
        keywords=tokens[:6],
        source_email_hash=audit_hash,
        notes=notes,
        sender_alias=alias,
        subject_tokens=tokens,
        body_keywords=bkw,
    )
    logger.debug(
        f"✅ Rule {rule_id} built: scope={effective_scope}, subject_words={len(tokens)}, "
        f"body_keywords={len(bkw)}, category={category}, action={action}"
    )
    if learn_from_correction:
        try:
            from gmail.ml_classifier import CategoryClassifier
            CategoryClassifier(account_id="profile").add_example(
                raw_sender or sender, subject, body, category
            )
        except Exception as ml_exc:
            logger.warning("Could not add rule correction to ML examples: %s", ml_exc)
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