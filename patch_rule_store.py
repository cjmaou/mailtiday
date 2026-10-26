#!/usr/bin/env python3
"""patch_user_rule_store.py — Add get_default_action_for_category() and invalidate_user_rule_store()"""
import shutil
from datetime import datetime
from pathlib import Path

TARGET = Path("learning/user_rule_store.py")
BACKUP = TARGET.with_suffix(f".py.bak_{datetime.now().strftime('%Y%m%d_%H%M%S')}")

# ── Patch 1: add get_default_action_for_category() to the UserRuleStore class ──
OLD_CLEAR = '''    def clear(self):
        """Clear all user rules."""
        self.rules = []
        self._stats = {"hits": 0, "misses": 0, "rules_created": 0}
        if self.cache_file.exists():
            self.cache_file.unlink()
        logger.info("User rule store cleared")'''

NEW_CLEAR = '''    def clear(self):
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
        return best.get("action") or None'''

# ── Patch 2: replace the singleton block at the bottom ──
OLD_SINGLETON = '''# ─── Singleton, matching the convention in cache_pattern.py / cache_sender.py ──

_user_rule_store = None


def get_user_rule_store() -> UserRuleStore:
    global _user_rule_store
    if _user_rule_store is None:
        _user_rule_store = UserRuleStore()
    return _user_rule_store'''

NEW_SINGLETON = '''# ─── Singleton, matching the convention in cache_pattern.py / cache_sender.py ──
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
    logger.debug("🔄 UserRuleStore singleton invalidated — will reload on next access")'''


def main() -> None:
    content = TARGET.read_text(encoding="utf-8")
    original = content
    ok = missed = 0

    for old, new, desc in [
        (OLD_CLEAR,     NEW_CLEAR,     "add get_default_action_for_category()"),
        (OLD_SINGLETON, NEW_SINGLETON, "replace singleton block + add invalidate_user_rule_store()"),
    ]:
        if old in content:
            content = content.replace(old, new, 1)
            print(f"  ✅ {desc}")
            ok += 1
        else:
            print(f"  ⚠️  NOT FOUND — {desc}")
            missed += 1

    if content != original:
        shutil.copy2(TARGET, BACKUP)
        TARGET.write_text(content, encoding="utf-8")
        print(f"\n💾 Written ({ok} patches). Backup → {BACKUP.name}")
    else:
        print("\nℹ️  No changes written.")

    if missed:
        print(f"⚠️  {missed} patch(es) not found — check if already applied or source shifted.")


if __name__ == "__main__":
    main()