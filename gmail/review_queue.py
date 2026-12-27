from __future__ import annotations
# gmail/review_queue.py
"""
Confidence-based review queue for the Telegram/web-dashboard correction
workflow.

Flow:
    classify.py → should_flag_for_review() → ReviewQueue.enqueue()
    Telegram/dashboard → ReviewQueue.resolve() → apply_correction_to_rule_store()
    → learning/user_rule_store.py (same sender auto-handled next time, no LLM)

Category actions come from CategoryConfig, compiled from the authoring YAML.
User rules teach category matches, but cannot override an explicit configuration action.
"""

import hashlib
import json
import logging
import os
import time
from functools import wraps
from pathlib import Path
from typing import Any, Dict, List, Optional

from utils.file_lock import profile_file_lock

logger = logging.getLogger(__name__)

DEFAULT_CONFIDENCE_THRESHOLD = 0.75


def _expense_awaiting_approval(entry: Dict[str, Any]) -> bool:
    category = entry.get("corrected_category") or entry.get("primary_category") or entry.get("category") or ""
    return (str(category).strip().upper() == "FINANCE_EXPENSE"
            and entry.get("receipt_saved") is not True)


def _entry_key(items: Dict[str, Any], account: str, message_id: str) -> str:
    encoded = json.dumps([account, message_id], ensure_ascii=True).encode("utf-8")
    qualified = "r" + hashlib.sha256(encoded).hexdigest()[:24]

    def matches(key: str) -> bool:
        entry = items.get(key)
        return (
            isinstance(entry, dict)
            and entry.get("account_email") == account
            and entry.get("source_message_id", key) == message_id
        )

    if matches(message_id):
        return message_id
    if matches(qualified):
        return qualified
    if message_id not in items:
        return message_id
    if qualified in items:
        raise ValueError("Review queue identifier collision; existing entries were preserved.")
    return qualified


def _lock_queue(method):
    @wraps(method)
    def locked(cls, *args, **kwargs):
        path = cls.get_path()
        with profile_file_lock(path.with_name(path.name + ".lock")):
            return method(cls, *args, **kwargs)
    return locked


# ── Action resolver ───────────────────────────────────────────────────────────

def _resolve_action_for_category(category: str) -> str:
    """Resolve category action from the compiled YAML policy."""
    from gmail.category_config import get_category_config
    return get_category_config().get_default_action(category)


def _category_default_action(category: str) -> str:
    """Default action for a category taken from the category config itself (NOT from some other
    sender's rule - one READ rule must not turn every later correction to that category into READ)."""
    category_upper = category.strip().upper()
    from gmail.category_config import get_category_config
    return get_category_config().get_default_action(category_upper)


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
        action = _category_default_action(corrected_category)

        # Protection restricts the action, not the user's category correction.
        from .safety import is_protected
        if action == "READ" and (
            is_protected(corrected_category, raw_sender or sender, subject)
            or is_protected(corrected_category, sender, subject)
        ):
            action = "KEEP"
            result["reason"] = "sensitive sender/category/subject - correction learned, email kept unread"
            logger.warning(
                f"🛡️ Learning {corrected_category}/KEEP for protected sender {raw_sender or sender!r}; "
                "the category correction is saved without allowing auto-read."
            )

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
        if not rule_id:
            result["reason"] = "No rule was created."
            return result
        result.update(ok=True, rule_id=rule_id, summary=f"{corrected_category} / {action}")

        try:
            from gmail.ml_classifier import CategoryClassifier
            CategoryClassifier(account_id="profile").add_example(
                raw_sender or sender, subject, body, corrected_category
            )
        except Exception as ml_exc:
            logger.warning("Could not add confirmed correction to ML: %s", ml_exc)

        logger.debug(f"✅ Correction applied as rule {rule_id}: {raw_sender or sender} -> {corrected_category}/{action}")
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
            raise

    @staticmethod
    def _prune(data: Dict[str, Any], max_age_days: int = 45) -> int:
        """Drop old completed decisions, retaining unresolved expense approvals."""
        cutoff = int(time.time()) - max_age_days * 86400
        def _age_ts(v: Dict[str, Any]) -> int:
            if v.get("status") == "resolved":
                return int(v.get("resolved_at", 0) or 0)
            return int(v.get("flagged_at", 0) or 0)

        stale = [k for k, v in data["items"].items()
             if v.get("status") in ("resolved", "logged") and _age_ts(v) < cutoff
             and not (v.get("status") == "resolved" and _expense_awaiting_approval(v))]
        for k in stale:
            del data["items"][k]
        return len(stale)

    @classmethod
    @_lock_queue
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

        entry_key = _entry_key(data["items"], account_email, msg_id)
        existing = data["items"].get(entry_key)
        if (existing and (existing.get("status") == "pending" or
                  (existing.get("status") == "resolved" and _expense_awaiting_approval(existing)))
                and existing.get("account_email") == account_email):
            return  # idempotent per (account, message_id)

        data["items"][entry_key] = {
            "account_email":    account_email,
            "sender":           item.get("sender", ""),
            "raw_from":         raw_from[:300],
            "subject":          item.get("subject", ""),
            "body":             (body or "")[:2000],
            "primary_category": item.get("primary_category", ""),
            "vendor":           item.get("vendor", ""),
            "amount":           item.get("amount", 0.0),
            "date":             item.get("date", ""),
            "card_last4":       item.get("card_last4", "0000"),
            "currency":         item.get("currency", ""),
            "receipt_saved":    item.get("receipt_saved"),
            "confidence":       item.get("confidence"),
            "classification_source": item.get("classification_source", ""),
            "llm_used":         bool(item.get("llm_used")),
            "reason":           reason,
            "status":           "pending",
            "flagged_at":       int(time.time()),
        }
        if entry_key != msg_id:
            data["items"][entry_key]["source_message_id"] = msg_id
        cls._prune(data)
        cls._save(data)
        logger.debug(f"📋 Flagged for review: {msg_id[:10]}… ({reason})")

    @classmethod
    @_lock_queue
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
            entry_key = _entry_key(data["items"], account_email, msg_id)
            existing = data["items"].get(entry_key)
            if (existing and (existing.get("status") == "pending" or
                          (existing.get("status") == "resolved" and _expense_awaiting_approval(existing)))
                    and existing.get("account_email") == account_email):
                continue
            category = str(item.get("primary_category") or item.get("category") or "").upper()
            review_reason = item.get("review_reason") or ""
            data["items"][entry_key] = {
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
                "card_last4":       item.get("card_last4", "0000"),
                "currency":         item.get("currency", ""),
                "receipt_saved":    item.get("receipt_saved"),
                "confidence":       item.get("confidence"),
                "classification_source": item.get("classification_source", ""),
                "llm_used":         bool(item.get("llm_used")),
                "reason":           review_reason or item.get("reason", ""),
                "status":           "pending" if item.get("needs_review") else "logged",
                "flagged_at":       now,
            }
            if entry_key != msg_id:
                data["items"][entry_key]["source_message_id"] = msg_id
            written += 1
        if written:
            cls._prune(data)
            cls._save(data)
        return written

    @classmethod
    def list_recent(cls, limit: int = 10) -> List[Dict[str, Any]]:
        """Newest-first decision log (logged + pending + resolved), consistently sorted by timestamp,
        with message_id as secondary key for stable ordering."""
        data = cls._load()
        rows = [{"message_id": k, **v} for k, v in data["items"].items()]
        # Primary: newest first by flagged_at timestamp; Secondary: stable sort by message_id
        rows.sort(
            key=lambda e: (-int(e.get("flagged_at", 0) or 0), e.get("message_id", "")),
        )
        return rows[:limit]

    @classmethod
    def list_processed_between(cls, start: float, end: float) -> List[Dict[str, Any]]:
        """Return decision-log entries processed in the given time interval."""
        data = cls._load()
        rows = [
            {"message_id": key, **entry}
            for key, entry in data["items"].items()
            if start <= (entry.get("flagged_at") or 0) < end
        ]
        rows.sort(key=lambda entry: (-entry.get("flagged_at", 0), entry["message_id"]))
        return rows

    @classmethod
    def list_pending(cls) -> List[Dict[str, Any]]:
        """Include older category-confirmed expenses that were never saved."""
        data = cls._load()
        return [
            {"message_id": msg_id, **entry}
            for msg_id, entry in data["items"].items()
            if entry.get("status") == "pending"
            or (entry.get("status") == "resolved" and _expense_awaiting_approval(entry))
        ]

    @classmethod
    def get(cls, message_id: str) -> Optional[Dict[str, Any]]:
        data  = cls._load()
        entry = data["items"].get(str(message_id))
        if entry is None:
            return None
        return {"message_id": str(message_id), **entry}

    @classmethod
    @_lock_queue
    def approve_expense(cls, message_id: str, settings) -> Dict[str, Any]:
        """Serialize concurrent Telegram taps and retain the item on failure."""
        from .expense_approval import approve_expense
        data = cls._load()
        entry = data["items"].get(str(message_id))
        if entry is None:
            raise ValueError("Item no longer in the decision log")
        result = approve_expense({"message_id": str(message_id), **entry}, settings)
        entry.update(receipt_saved=True, receipt_status="saved", status="resolved",
                     resolved_by="telegram", resolved_at=int(time.time()))
        entry["body"] = ""
        cls._save(data)
        return result

    @classmethod
    @_lock_queue
    def resolve_with_result(
        cls,
        message_id: str,
        corrected_category: Optional[str] = None,
        corrected_vendor: Optional[str] = None,
        resolved_by: str = "telegram",
    ) -> Dict[str, Any]:
        """Confirm a category; unsaved purchases remain pending for approval."""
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

        if corrected_category:
            entry["corrected_category"] = corrected_category
        if corrected_vendor:
            entry["corrected_vendor"] = corrected_vendor
        awaiting_expense = _expense_awaiting_approval(entry)
        if awaiting_expense:
            entry["status"] = "pending"
            entry["category_confirmed"] = True
            entry.pop("resolved_by", None)
            entry.pop("resolved_at", None)
        else:
            entry["status"] = "resolved"
            entry["resolved_by"] = resolved_by
            entry["resolved_at"] = int(time.time())
            entry["body"] = ""  # no longer needed after a completed review
        cls._save(data)
        out["ok"] = True
        out["expense_pending"] = awaiting_expense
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