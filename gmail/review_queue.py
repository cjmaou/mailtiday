from __future__ import annotations
# gmail/review_queue.py
"""
Confidence-based review queue for the Telegram/web-dashboard correction
workflow.

Flow:
    classify.py → should_flag_for_review() → ReviewQueue.enqueue()
    Telegram/dashboard → ReviewQueue.resolve() → apply_correction_to_rule_store()
    → learning/user_rule_store.py (same sender auto-handled next time, no LLM)

Rule resolution priority (runtime — categories.yaml is BUILD-TIME ONLY):
    1. User rules (learning/user_rule_store)   — highest, human-confirmed
    2. categories.enc  (via CategoryConfig)    — standard release
    3. Hardcoded _CATEGORY_ACTION_FALLBACK     — last resort, logs warning
"""

import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

DEFAULT_CONFIDENCE_THRESHOLD = 0.75


# ── Fallback table ────────────────────────────────────────────────────────────
# Used ONLY when both user rules and categories.enc are unavailable.
# config/categories.yaml is NEVER read at runtime — it is a build-time artifact.
_CATEGORY_ACTION_FALLBACK: Dict[str, str] = {
    "FINANCE_TRANSACTION":      "GENERATE",
    "FINANCE_STATEMENT":        "READ",
    "FINANCE_INVESTMENT_ALERT": "READ",
    "MARKETING":                "READ",
    "SHIPPING_UPDATE":          "READ",
    "SOCIAL_MEDIA":             "READ",
    "NEWS_DIGESTS":             "READ",
    "SPAM_LOW_VALUE":           "READ",
    "OTHER":                    "KEEP",
}


# ── Action resolver ───────────────────────────────────────────────────────────

def _resolve_action_for_category(category: str) -> str:
    """
    Resolve the default_action for a category.

    Priority (highest → lowest):
      1. User rules  — learning/user_rule_store  (human-confirmed, runtime)
      2. categories.enc — gmail/category_config  (standard release, encrypted)
      3. Hardcoded fallback                      (warns if reached)

    config/categories.yaml is NEVER read here — it is a build-time artifact
    used only by scripts/encrypt_category.py.
    """
    category_upper = category.strip().upper()

    # ── 1. User rules ─────────────────────────────────────────────────────
    try:
        from learning.user_rule_store import get_user_rule_store
        store  = get_user_rule_store()
        action = store.get_default_action_for_category(category_upper)
        if action:
            logger.debug(
                f"✅ default_action for '{category_upper}' "
                f"from user rules: {action}"
            )
            return action
    except Exception as exc:
        logger.debug(f"user_rule_store lookup skipped: {exc}")

    # ── 2. categories.enc via CategoryConfig ──────────────────────────────
    try:
        from gmail.category_config import get_category_config
        action = get_category_config().get_default_action(category_upper)
        # get_default_action returns 'KEEP' as its own fallback — only
        # trust it if the category was actually found in the config.
        if get_category_config().get_category(category_upper) is not None:
            logger.debug(
                f"✅ default_action for '{category_upper}' "
                f"from categories.enc: {action}"
            )
            return action
    except Exception as exc:
        logger.debug(f"category_config lookup skipped: {exc}")

    # ── 3. Hardcoded fallback ─────────────────────────────────────────────
    fallback = _CATEGORY_ACTION_FALLBACK.get(category_upper, "KEEP")
    logger.warning(
        f"⚠️ Could not resolve default_action for '{category_upper}' "
        f"from user rules or categories.enc — using hardcoded fallback '{fallback}'."
    )
    return fallback


def apply_correction_to_rule_store(
    sender: str,
    subject: str,
    body: str,
    corrected_category: str,
) -> None:
    """
    Write a correction into the durable per-sender rule store so the same
    sender is auto-handled — bypassing the LLM — from now on.

    After writing, the singleton is invalidated so the classifier picks up
    the new rule immediately without a restart.
    """
    try:
        from learning.rule_builder import build_rule
        from learning.user_rule_store import invalidate_user_rule_store

        action = _resolve_action_for_category(corrected_category)

        # 🛡️ Never create an auto-READ rule for a protected sender
        from .safety import is_protected
        if str(action).upper() == "READ" and is_protected(
            corrected_category, sender, subject
        ):
            logger.warning(
                f"🛡️ Refused to create a READ rule for protected sender "
                f"{sender!r} (category {corrected_category}); "
                f"correction recorded in the review queue only."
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

        # ── Invalidate singleton so classifier reloads rules immediately ──
        invalidate_user_rule_store()

        logger.info(
            f"✅ Correction applied as rule {rule_id}: "
            f"{sender} -> {corrected_category}/{action}"
        )
    except Exception as exc:
        logger.error(f"Failed to apply correction to rule store: {exc}")


# ── Queue path ────────────────────────────────────────────────────────────────

def get_queue_path() -> Path:
    base_path = Path.home() / ".gmail_agent" / "cache"
    base_path.mkdir(parents=True, exist_ok=True)
    return base_path / "review_queue.json"


def should_flag_for_review(
    item: Dict[str, Any],
    threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    guardrail_failed: bool = False,
) -> bool:
    confidence = item.get("confidence")
    if confidence is None:
        return True
    if not isinstance(confidence, (int, float)):
        logger.warning(
            f"Non-numeric confidence value {confidence!r} on item "
            f"{item.get('id')} - treating as trusted."
        )
        return False
    if confidence < threshold:
        return True
    if guardrail_failed:
        return True
    return False


# ── ReviewQueue ───────────────────────────────────────────────────────────────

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
        except Exception as exc:
            logger.error(f"Failed to read review queue: {exc}")
            return {"items": {}}

    @classmethod
    def _save(cls, data: Dict[str, Any]) -> None:
        path = cls.get_path()
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception as exc:
            logger.error(f"Failed to write review queue: {exc}")

    @classmethod
    def enqueue(
        cls,
        item: Dict[str, Any],
        account_email: str,
        reason: str,
        body: str = "",
    ) -> None:
        data   = cls._load()
        msg_id = str(item.get("id", ""))
        if not msg_id:
            logger.warning("Refusing to enqueue a review item with no message id")
            return

        data["items"][msg_id] = {
            "account_email":    account_email,
            "sender":           item.get("sender", ""),
            "subject":          item.get("subject", ""),
            "body":             (body or "")[:2000],
            "primary_category": item.get("primary_category", ""),
            "vendor":           item.get("vendor", ""),
            "amount":           item.get("amount", 0.0),
            "date":             item.get("date", ""),
            "confidence":       item.get("confidence"),
            "reason":           reason,
            "status":           "pending",
            "flagged_at":       int(time.time()),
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
        data  = cls._load()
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
        data  = cls._load()
        entry = data["items"].get(str(message_id))
        if entry is None:
            logger.warning(f"resolve() called for unknown review item {message_id}")
            return False

        entry["status"]      = "resolved"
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