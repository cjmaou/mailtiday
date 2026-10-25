from __future__ import annotations
# gmail/review_queue.py
"""
Confidence-based review queue for the Telegram/web-dashboard correction
workflow.

Design mirrors gmail/account_manager.py's UnifiedTracker (file-based JSON
under ~/.gmail_agent/cache), so this fits the project's existing
conventions rather than introducing a new storage pattern.

Flow:
    classify.py produces classified items, each now carrying an explicit
    "confidence" field (0.0-1.0) - see the confidence fix applied to
    classify.py alongside this module.
      -> should_flag_for_review() decides which ones need a human look
      -> ReviewQueue.enqueue() persists them
      -> Telegram digest / web dashboard read ReviewQueue.list_pending()
      -> ReviewQueue.resolve() records the correction AND applies it to
         the rule store, so the same sender never needs review again

INTEGRATION POINT: apply_correction_to_rule_store() below is a thin,
clearly-isolated adapter onto learning/user_rule_store.py /
learning/rule_builder.py, which weren't available to verify against when
this was written. It's written against the interface documented in
classify.py's own usage (check_user_rules(sender, subject, body) ->
{"category":..., "action":..., "confidence":...}), so the shape it needs
to write is inferable, but the exact write API (add_rule? save_rule?)
needs a real pass once those two files are available - see the TODO
inside that function. Nothing else in this module depends on guessing at
that interface; the queue itself is fully correct and testable without it.
"""

import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

DEFAULT_CONFIDENCE_THRESHOLD = 0.75


def get_queue_path() -> Path:
    base_path = Path.home() / ".gmail_agent" / "cache"
    base_path.mkdir(parents=True, exist_ok=True)
    return base_path / "review_queue.json"


def should_flag_for_review(
    item: Dict[str, Any],
    threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    guardrail_failed: bool = False,
) -> bool:
    """Decide whether a classified item needs human review.

    item: one entry from classify.py's `classified` list (now carrying an
        explicit "confidence" field - see the classify.py fix).
    guardrail_failed: pass True when a downstream guardrail (generate.py's
        vendor-validity check, the date-resolution future-date fallback,
        the trade-confirmation exclusion, etc.) had to intervene on this
        item - see the generate.py hook that calls this. A guardrail
        needing to intervene is itself a signal worth surfacing, even at
        high stated confidence, since it means the raw extraction didn't
        hold up to a sanity check.
    """
    confidence = item.get("confidence")
    if confidence is None:
        # No confidence available at all (shouldn't happen after the
        # classify.py fix, but fail toward reviewing rather than silently
        # trusting an item with no signal either way).
        return True
    if not isinstance(confidence, (int, float)):
        # Defensive guard: a non-numeric confidence (e.g. a stray string
        # match-type label instead of a 0-1 score - see the classify.py
        # note on learning.graph_integration.check_user_rules()) must not
        # crash this comparison. Treat as trusted rather than raise.
        logger.warning(f"Non-numeric confidence value {confidence!r} on item {item.get('id')} - treating as trusted.")
        return False
    if confidence < threshold:
        return True
    if guardrail_failed:
        return True
    return False


class ReviewQueue:
    """File-based storage for items flagged for human review."""

    @staticmethod
    def get_path() -> Path:
        return get_queue_path()

    @classmethod
    def _load(cls) -> Dict[str, Any]:
        path = cls.get_path()
        if not path.exists() or path.stat().st_size == 0:
            return {"items": {}}
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if "items" not in data:
                    data["items"] = {}
                return data
        except Exception as e:
            logger.error(f"Failed to read review queue: {e}")
            return {"items": {}}

    @classmethod
    def _save(cls, data: Dict[str, Any]) -> None:
        path = cls.get_path()
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            logger.error(f"Failed to write review queue: {e}")

    @classmethod
    def enqueue(cls, item: Dict[str, Any], account_email: str, reason: str, body: str = "") -> None:
        """Record a classified item as needing review. Idempotent per
        message id - re-enqueuing an already-pending item just refreshes
        its reason/flagged_at rather than duplicating it.

        `body` is stored (truncated) alongside the entry so that if a
        correction is made later, rule_builder.build_rule() has real
        subject/body text to work with - the original email.message.Message
        object doesn't survive a process restart, but this small text
        snippet does.
        """
        data = cls._load()
        msg_id = str(item.get("id", ""))
        if not msg_id:
            logger.warning("Refusing to enqueue a review item with no message id")
            return

        data["items"][msg_id] = {
            "account_email": account_email,
            "sender": item.get("sender", ""),
            "subject": item.get("subject", ""),
            "body": (body or "")[:2000],
            "primary_category": item.get("primary_category", ""),
            "vendor": item.get("vendor", ""),
            "amount": item.get("amount", 0.0),
            "date": item.get("date", ""),
            "confidence": item.get("confidence"),
            "reason": reason,
            "status": "pending",
            "flagged_at": int(time.time()),
        }
        cls._save(data)
        logger.info(f"📋 Flagged for review: {msg_id[:10]}… ({reason})")

    @classmethod
    def list_pending(cls) -> List[Dict[str, Any]]:
        data = cls._load()
        return [
            {"message_id": msg_id, **entry}
            for msg_id, entry in data["items"].items()
            if entry.get("status") == "pending"
        ]

    @classmethod
    def get(cls, message_id: str) -> Optional[Dict[str, Any]]:
        data = cls._load()
        entry = data["items"].get(str(message_id))
        if entry is None:
            return None
        return {"message_id": str(message_id), **entry}

    @classmethod
    def resolve(
        cls,
        message_id: str,
        corrected_category: Optional[str] = None,
        corrected_vendor: Optional[str] = None,
        resolved_by: str = "telegram",
    ) -> bool:
        """Mark an item resolved and, if a correction was actually made
        (not just a confirmation), apply it to the rule store so the same
        sender is auto-handled next time.

        Returns False if the message_id isn't a known pending item.
        """
        data = cls._load()
        entry = data["items"].get(str(message_id))
        if entry is None:
            logger.warning(f"resolve() called for unknown review item {message_id}")
            return False

        entry["status"] = "resolved"
        entry["resolved_by"] = resolved_by
        entry["resolved_at"] = int(time.time())
        if corrected_category:
            entry["corrected_category"] = corrected_category
        if corrected_vendor:
            entry["corrected_vendor"] = corrected_vendor
        cls._save(data)

        if corrected_category and corrected_category != entry.get("primary_category"):
            apply_correction_to_rule_store(
                sender=entry.get("sender", ""),
                subject=entry.get("subject", ""),
                body=entry.get("body", ""),
                corrected_category=corrected_category,
            )

        return True

    @classmethod
    def pending_count(cls) -> int:
        return len(cls.list_pending())


# Fallback only - used if config/categories.yaml can't be found/parsed.
# The real source of truth is that file's own default_action field; this
# exists so a missing/misconfigured path doesn't hard-crash a correction.
_CATEGORY_ACTION_FALLBACK = {
    "FINANCE_TRANSACTION": "GENERATE",
    "FINANCE_STATEMENT": "READ",
    "FINANCE_INVESTMENT_ALERT": "READ",
    "MARKETING": "READ",
    "SHIPPING_UPDATE": "READ",
    "OTHER": "KEEP",
}


def _resolve_action_for_category(category: str) -> str:
    """Look up the real default_action from config/categories.yaml (the
    single source of truth per that file's own header comment), so this
    never silently drifts out of sync with it as categories.yaml evolves.
    Falls back to a small hardcoded map (covering Telegram's quick-pick
    categories) only if the yaml can't be found or parsed."""
    candidates = []
    env_path = os.getenv("GMAIL_AGENT_CATEGORIES_YAML")
    if env_path:
        candidates.append(Path(env_path))
    # gmail/review_queue.py -> project root -> config/categories.yaml
    candidates.append(Path(__file__).resolve().parent.parent / "config" / "categories.yaml")
    candidates.append(Path("config/categories.yaml"))

    for path in candidates:
        try:
            if path.exists():
                import yaml
                data = yaml.safe_load(path.read_text())
                action = data.get("categories", {}).get(category, {}).get("default_action")
                if action:
                    return action
        except Exception as e:
            logger.debug(f"Could not read {path} for category action lookup: {e}")

    fallback = _CATEGORY_ACTION_FALLBACK.get(category, "KEEP")
    logger.warning(
        f"⚠️ Could not resolve default_action for '{category}' from config/categories.yaml - "
        f"using fallback '{fallback}'. Set GMAIL_AGENT_CATEGORIES_YAML if it lives elsewhere."
    )
    return fallback


def apply_correction_to_rule_store(sender: str, subject: str, body: str, corrected_category: str) -> None:
    """Write a correction into the durable per-sender rule store (see
    learning/rule_builder.py + learning/user_rule_store.py) so the same
    sender is auto-handled - bypassing the LLM entirely - from now on.
    classify.py's own pipeline already checks user rules before ever
    calling the LLM (via learning.graph_integration.check_user_rules(),
    which reads from the same UserRuleStore that build_rule() writes to),
    so this closes that loop rather than introducing a new one.

    Uses match_scope="exact_sender" (the safest default) - a single
    Telegram correction shouldn't silently reclassify an entire domain.
    """
    try:
        from learning.rule_builder import build_rule

        action = _resolve_action_for_category(corrected_category)

        # 🛡️ Never create an auto-READ rule for a protected (government/tax/
        # legal/security) sender - see gmail/safety.py.
        from .safety import is_protected
        if str(action).upper() == "READ" and is_protected(corrected_category, sender, subject):
            logger.warning(
                f"🛡️ Refused to create a READ rule for protected sender {sender!r} "
                f"(category {corrected_category}); correction recorded in the review queue only."
            )
            return

        rule_id = build_rule(
            sender=sender,
            subject=subject,
            body=body,
            category=corrected_category,
            action=action,
            match_scope="exact_sender",
            notes="Correction via Telegram review workflow",
        )
        logger.info(f"✅ Correction applied as rule {rule_id}: {sender} -> {corrected_category}/{action}")
    except Exception as e:
        logger.error(f"Failed to apply correction to rule store: {e}")
