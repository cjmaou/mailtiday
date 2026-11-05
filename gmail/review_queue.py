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


def _category_default_action(category: str) -> str:
    """Default action for a category taken from the category config itself (NOT from some other
    sender's rule - one READ rule must not turn every later correction to that category into READ)."""
    category_upper = category.strip().upper()
    try:
        from gmail.category_config import get_category_config
        cfg = get_category_config()
        if cfg.get_category(category_upper) is not None:
            return str(cfg.get_default_action(category_upper)).upper()
    except Exception as exc:
        logger.debug(f"category_config default-action lookup skipped: {exc}")
    return _CATEGORY_ACTION_FALLBACK.get(category_upper, "KEEP")


def apply_correction_to_rule_store(
    sender: str,
    subject: str,
    body: str,
    corrected_category: str,
    raw_sender: str = "",
) -> Dict[str, Any]:
    """
    Turn a correction into a durable rule (sender + subject words + body keywords).

    Returns {"ok": bool, "rule_id": str|None, "summary": str, "reason": str}. NEVER raises and
    NEVER pretends: when no rule was created, `reason` says why, so the user is told the truth.
    """
    result: Dict[str, Any] = {"ok": False, "rule_id": None, "summary": "", "reason": ""}
    try:
        from learning.rule_builder import build_rule
        from learning.user_rule_store import UserRuleStore, get_user_rule_store, invalidate_user_rule_store

        action = _category_default_action(corrected_category)

        # 🛡️ Never create an auto-READ rule for a protected sender / category / subject.
        # Check the real From header AND the classifier's display-name sender.
        from .safety import is_protected
        if action == "READ" and (
            is_protected(corrected_category, raw_sender or sender, subject)
            or is_protected(corrected_category, sender, subject)
        ):
            result["reason"] = ("this sender/category is protected (government, health, identity, tax, "
                                "security...) and must never be auto-marked read, so no auto-read rule was created")
            logger.warning(
                f"🛡️ Refused to create a READ rule for protected sender {raw_sender or sender!r} "
                f"(category {corrected_category}); correction recorded in the review queue only."
            )
            return result

        rule_id = build_rule(
            sender=sender,
            subject=subject,
            body=body,
            category=corrected_category,
            action=action,
            match_scope="exact_sender",
            notes="Correction via Telegram review workflow",
            raw_sender=raw_sender,
        )

        # Reload so the classifier sees the rule immediately (the store also auto-reloads on change)
        invalidate_user_rule_store()
        rule = get_user_rule_store().get_rule(rule_id)
        result.update(
            ok=True,
            rule_id=rule_id,
            summary=UserRuleStore.describe_rule(rule) if rule else f"{rule_id} → {corrected_category} ({action})",
        )
        logger.info(f"✅ Correction applied as rule {rule_id}: {raw_sender or sender} -> {corrected_category}/{action}")
    except Exception as exc:
        logger.error(f"Failed to apply correction to rule store: {exc}", exc_info=True)
        result["reason"] = f"internal error while saving the rule ({type(exc).__name__}: {exc})"
    return result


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
            tmp = path.with_suffix(".json.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp, path)  # atomic: no half-written queue file
        except Exception as exc:
            logger.error(f"Failed to write review queue: {exc}")

    @staticmethod
    def _prune(data: Dict[str, Any], max_age_days: int = 45) -> int:
        """Drop resolved items older than max_age_days (they only bloat the file)."""
        cutoff = int(time.time()) - max_age_days * 86400
        def _age_ts(v: Dict[str, Any]) -> int:
            if v.get("status") == "resolved":
                return int(v.get("resolved_at", 0) or 0)
            return int(v.get("flagged_at", 0) or 0)

        stale = [k for k, v in data["items"].items()
                 if v.get("status") in ("resolved", "logged") and _age_ts(v) < cutoff]
        for k in stale:
            del data["items"][k]
        return len(stale)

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

        # The classifier's `sender` can be a display name ("Chase"); keep the REAL From header too,
        # so a correction can become a rule keyed on the true address/domain.
        raw_from = ""
        try:
            from .safety import _header
            raw_from = _header(item.get("msg"), "From") or ""
        except Exception:
            pass

        existing = data["items"].get(msg_id)
        if (existing and existing.get("status") == "pending"
                and existing.get("account_email") == account_email):
            return  # idempotent per (account, message_id)

        data["items"][msg_id] = {
            "account_email":    account_email,
            "sender":           item.get("sender", ""),
            "raw_from":         raw_from[:300],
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
        cls._prune(data)
        cls._save(data)
        logger.info(f"📋 Flagged for review: {msg_id[:10]}… ({reason})")

    @classmethod
    def record_decisions(cls, account_email: str, items: List[Dict[str, Any]]) -> int:
        """Log every processed email (READ / KEEP / GENERATE ...) so the user can review and
        correct any decision later. Items flagged needs_review go straight to the pending queue;
        the rest are stored as status "logged" (browsable via /recent, not pushed).
        Entries already pending for the same account are left untouched. Returns rows written."""
        data = cls._load()
        now = int(time.time())
        written = 0
        for item in items or []:
            msg_id = str(item.get("id") or "")
            if not msg_id:
                continue
            existing = data["items"].get(msg_id)
            if (existing and existing.get("status") == "pending"
                    and existing.get("account_email") == account_email):
                continue
            category = str(item.get("primary_category") or item.get("category") or "").upper()
            review_reason = item.get("review_reason") or ""
            data["items"][msg_id] = {
                "account_email":    account_email,
                "sender":           item.get("sender", ""),
                "raw_from":         str(item.get("raw_from") or "")[:300],
                "subject":          item.get("subject", ""),
                "body":             str(item.get("body") or "")[:2000],
                "primary_category": category,
                "action":           str(item.get("action") or "").upper(),
                "vendor":           item.get("vendor", ""),
                "amount":           item.get("amount", 0.0),
                "date":             item.get("date", ""),
                "confidence":       item.get("confidence"),
                "reason":           review_reason or item.get("reason", ""),
                "status":           "pending" if item.get("needs_review") else "logged",
                "flagged_at":       now,
            }
            written += 1
        if written:
            cls._prune(data)
            cls._save(data)
        return written

    @classmethod
    def list_recent(cls, limit: int = 10) -> List[Dict[str, Any]]:
        """Newest-first decision log (logged + pending + resolved)."""
        data = cls._load()
        rows = [{"message_id": k, **v} for k, v in data["items"].items()]
        rows.sort(key=lambda e: int(e.get("flagged_at", 0) or 0), reverse=True)
        return rows[:limit]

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
    def resolve_with_result(
        cls,
        message_id: str,
        corrected_category: Optional[str] = None,
        corrected_vendor: Optional[str] = None,
        resolved_by: str = "telegram",
    ) -> Dict[str, Any]:
        """Resolve a review item and report exactly what happened:
        {"ok", "rule_created", "rule_id", "summary", "reason"}."""
        out: Dict[str, Any] = {"ok": False, "rule_created": False, "rule_id": None, "summary": "", "reason": ""}
        data  = cls._load()
        entry = data["items"].get(str(message_id))
        if entry is None:
            logger.warning(f"resolve() called for unknown review item {message_id}")
            out["reason"] = "item no longer in the review queue"
            return out

        wants_rule = bool(corrected_category) and (
            corrected_category.strip().upper() != str(entry.get("primary_category") or "").strip().upper()
        )
        if wants_rule:
            res = apply_correction_to_rule_store(
                sender=entry.get("sender", ""),
                subject=entry.get("subject", ""),
                body=entry.get("body", ""),
                corrected_category=corrected_category,
                raw_sender=entry.get("raw_from", ""),
            )
            out.update(rule_created=bool(res["ok"]), rule_id=res["rule_id"],
                       summary=res["summary"], reason=res["reason"])
            entry["rule_status"] = "created" if res["ok"] else "not_created"
            entry["rule_id"] = res["rule_id"]
            if res["reason"]:
                entry["rule_reason"] = res["reason"]
        else:
            out["reason"] = "category unchanged - no rule needed"

        entry["status"]      = "resolved"
        entry["resolved_by"] = resolved_by
        entry["resolved_at"] = int(time.time())
        if corrected_category:
            entry["corrected_category"] = corrected_category
        if corrected_vendor:
            entry["corrected_vendor"] = corrected_vendor
        entry["body"] = ""  # no longer needed once resolved - keeps the queue file small and private
        cls._save(data)
        out["ok"] = True
        return out

    @classmethod
    def resolve(
        cls,
        message_id: str,
        corrected_category: Optional[str] = None,
        corrected_vendor: Optional[str] = None,
        resolved_by: str = "telegram",
    ) -> bool:
        """Backward-compatible wrapper: True if the item was resolved."""
        return cls.resolve_with_result(
            message_id, corrected_category, corrected_vendor, resolved_by
        )["ok"]

    @classmethod
    def pending_count(cls) -> int:
        return len(cls.list_pending())