from __future__ import annotations
# ai_agent/learning/user_rule_store.py
"""
User-assisted self-learning: explicit rules taught by the user via the
Learning UI, as opposed to patterns/senders auto-learned from LLM output
(cache_pattern.py / cache_sender.py).

Stored separately from those caches, in the same cache directory:
    ~/.gmail_agent/cache/user_rules.json

Kept separate (rather than merged into patterns.json / sender_cache.json)
so provenance is always clear ("a human said so" vs "the LLM inferred this"),
and so user rules can be given priority on a tie without touching the
auto-learned caches at all.
"""

import hashlib
import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional

logger = logging.getLogger(__name__)


def get_cache_dir() -> Path:
    """Same cache dir used by cache_pattern.py / cache_sender.py."""
    home = Path.home()
    cache_dir = home / ".gmail_agent" / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir


class RuleMatch(NamedTuple):
    rule_id: str
    category: str
    action: str
    confidence: str  # "exact_sender" | "sender_domain" | "keyword"
    matched_on: str


def _normalise_sender(sender: str) -> str:
    """Lower-case, strip display name, keep only the email address."""
    if not sender:
        return ""
    match = re.search(r"[\w.+-]+@[\w.-]+", sender.lower())
    return match.group() if match else sender.lower().strip()


def _domain_of(email_addr: str) -> str:
    if "@" not in email_addr:
        return ""
    return email_addr.split("@", 1)[1]


class UserRuleStore:
    """
    Stores and matches user-taught rules: "emails like this one are
    <category>, take action <action>".
    """

    def __init__(self):
        cache_dir = get_cache_dir()
        self.cache_file = cache_dir / "user_rules.json"
        self.rules: List[Dict[str, Any]] = []
        self._stats = {"hits": 0, "misses": 0, "rules_created": 0}
        self._load()

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def _load(self):
        if not self.cache_file.exists():
            logger.info("No user rule store found, starting fresh")
            return
        try:
            with open(self.cache_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.rules = data.get("rules", [])
            self._stats = data.get("stats", self._stats)
            logger.info(f"📚 Loaded {len(self.rules)} user rule(s) from {self.cache_file}")
        except Exception as e:
            logger.warning(f"Failed to load user rule store: {e}")
            self.rules = []

    def _save(self):
        try:
            data = {
                "version": "1.0",
                "updated": datetime.now().isoformat(),
                "rules": self.rules,
                "stats": self._stats,
            }
            with open(self.cache_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            logger.debug(f"User rule store saved to {self.cache_file}")
        except Exception as e:
            logger.warning(f"Failed to save user rule store: {e}")

    # ------------------------------------------------------------------
    # Writing rules
    # ------------------------------------------------------------------

    def add_rule(
        self,
        sender_pattern: str,
        category: str,
        action: str,
        match_scope: str = "exact_sender",
        subject_pattern: Optional[str] = None,
        keywords: Optional[List[str]] = None,
        source_email_hash: Optional[str] = None,
        notes: str = "",
    ) -> str:
        """
        Register a new user rule (or strengthen an existing identical one).

        match_scope: "exact_sender" | "sender_domain" | "sender_and_subject"
        """
        sender_pattern = _normalise_sender(sender_pattern)

        # If an identical rule already exists, just bump its usage rather
        # than creating a duplicate.
        for rule in self.rules:
            if (
                rule.get("sender_pattern") == sender_pattern
                and rule.get("match_scope") == match_scope
                and rule.get("subject_pattern") == subject_pattern
            ):
                rule["category"] = category
                rule["action"] = action
                rule["keywords"] = keywords or rule.get("keywords", [])
                rule["last_updated"] = datetime.now().isoformat()
                rule["uses"] = rule.get("uses", 0) + 1
                self._save()
                logger.info(f"📚 Updated existing user rule: {rule['rule_id']}")
                return rule["rule_id"]

        rule_id = f"rule_{len(self.rules) + 1}_{int(datetime.now().timestamp())}"
        new_rule = {
            "rule_id": rule_id,
            "sender_pattern": sender_pattern,
            "match_scope": match_scope,
            "subject_pattern": subject_pattern,
            "keywords": keywords or [],
            "category": category,
            "action": action,
            "source_email_hash": source_email_hash,
            "notes": notes,
            "created": datetime.now().isoformat(),
            "last_updated": datetime.now().isoformat(),
            "uses": 0,
        }
        self.rules.append(new_rule)
        self._stats["rules_created"] += 1
        self._save()
        logger.info(f"📚 New user rule learned: {sender_pattern} → {category}/{action} ({rule_id})")
        return rule_id

    def delete_rule(self, rule_id: str) -> bool:
        before = len(self.rules)
        self.rules = [r for r in self.rules if r.get("rule_id") != rule_id]
        changed = len(self.rules) != before
        if changed:
            self._save()
            logger.info(f"🗑️ Deleted user rule: {rule_id}")
        return changed

    # ------------------------------------------------------------------
    # Matching
    # ------------------------------------------------------------------

    def match(self, sender: str, subject: str, body: str) -> Optional[RuleMatch]:
        """
        Check whether an incoming email matches any user rule.
        Returns the highest-confidence match, or None.

        Priority: exact sender + subject match > exact sender match
                  > sender-domain match > keyword-only match.
        """
        sender_norm = _normalise_sender(sender)
        domain = _domain_of(sender_norm)
        subject = subject or ""
        body = body or ""

        best: Optional[RuleMatch] = None
        best_rank = -1

        for rule in self.rules:
            rank, matched_on = self._score_rule(rule, sender_norm, domain, subject, body)
            if rank > best_rank:
                best_rank = rank
                best = RuleMatch(
                    rule_id=rule["rule_id"],
                    category=rule["category"],
                    action=rule["action"],
                    confidence=matched_on,
                    matched_on=matched_on,
                )
                best_matching_rule = rule

        if best is not None and best_rank >= 0:
            best_matching_rule["uses"] = best_matching_rule.get("uses", 0) + 1
            best_matching_rule["last_used"] = datetime.now().isoformat()
            self._stats["hits"] += 1
            self._save()
            return best

        self._stats["misses"] += 1
        return None

    def _score_rule(self, rule: Dict, sender_norm: str, domain: str, subject: str, body: str):
        """Returns (rank, label). rank -1 means no match. Higher rank wins."""
        rule_sender = rule.get("sender_pattern", "")
        scope = rule.get("match_scope", "exact_sender")
        subject_pattern = rule.get("subject_pattern")
        keywords = rule.get("keywords", [])

        sender_matches = False
        if scope == "sender_domain":
            sender_matches = domain and rule_sender and domain == _domain_of(rule_sender) or domain == rule_sender
        else:
            sender_matches = sender_norm == rule_sender

        if not sender_matches:
            return -1, ""

        if subject_pattern:
            try:
                if re.search(subject_pattern, subject, re.IGNORECASE):
                    return 3, "exact_sender_and_subject"
            except re.error:
                logger.warning(f"Invalid subject_pattern in rule {rule.get('rule_id')}: {subject_pattern}")
            # sender matched but subject pattern present and didn't match —
            # don't fall through to a bare sender match for this rule.
            if keywords and any(kw.lower() in body.lower() or kw.lower() in subject.lower() for kw in keywords):
                return 1, "keyword"
            return -1, ""

        if scope == "sender_domain":
            return 1, "sender_domain"

        return 2, "exact_sender"

    # ------------------------------------------------------------------
    # Introspection / management
    # ------------------------------------------------------------------

    def list_rules(self) -> List[Dict[str, Any]]:
        return list(self.rules)

    def get_stats(self) -> Dict[str, Any]:
        total = self._stats.get("hits", 0) + self._stats.get("misses", 0)
        hit_rate = round(self._stats.get("hits", 0) / (total + 1) * 100, 1)
        return {
            "total_rules": len(self.rules),
            "hits": self._stats.get("hits", 0),
            "misses": self._stats.get("misses", 0),
            "rules_created": self._stats.get("rules_created", 0),
            "hit_rate": hit_rate,
            "cache_file": str(self.cache_file),
        }

    def clear(self):
        """Clear all user rules."""
        self.rules = []
        self._stats = {"hits": 0, "misses": 0, "rules_created": 0}
        if self.cache_file.exists():
            self.cache_file.unlink()
        logger.info("User rule store cleared")

    def get_default_action_for_category(self, category: str) -> Optional[str]:
        """
        Return the most recent user-confirmed action for a category.

        Scans all rules matching the category, returns the action from the
        most recently updated rule. Returns None if no matching rule exists
        so the caller can fall through to the next resolution source
        (categories.enc → hardcoded fallback).
        """
        category_upper = category.strip().upper()
        matching = [
            r for r in self.rules
            if r.get("category", "").strip().upper() == category_upper
        ]
        if not matching:
            return None
        # Most recently updated rule wins
        best = max(
            matching,
            key=lambda r: r.get("last_updated") or r.get("created") or "",
        )
        return best.get("action") or None


def hash_email_for_audit(sender: str, subject: str, body: str) -> str:
    """
    One-way audit hash so we can note *which* email a rule came from
    without retaining its (scrubbed) content indefinitely.
    """
    blob = f"{sender}|{subject}|{body}".encode("utf-8", errors="replace")
    return hashlib.sha256(blob).hexdigest()[:16]


# ─── Singleton, matching the convention in cache_pattern.py / cache_sender.py ──
# invalidate_user_rule_store() MUST be called after every write so the
# classifier picks up new rules immediately without a restart.

_user_rule_store: Optional[UserRuleStore] = None


def get_user_rule_store() -> UserRuleStore:
    global _user_rule_store
    if _user_rule_store is None:
        _user_rule_store = UserRuleStore()
    return _user_rule_store


def invalidate_user_rule_store() -> None:
    """
    Discard the in-memory singleton so the next call to get_user_rule_store()
    reloads from disk.

    Call this after any write (add_rule, delete_rule) so the classifier
    always sees the latest rules without a restart.
    """
    global _user_rule_store
    _user_rule_store = None
    logger.debug("🔄 UserRuleStore singleton invalidated — will reload on next access")