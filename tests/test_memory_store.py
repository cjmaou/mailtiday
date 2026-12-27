from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from gmail.cache_pattern import PatternCache
from gmail.cache_sender import SenderCache
from gmail.prompt_learner import PromptLearner
from gmail.ml_classifier import CategoryClassifier
from learning.memory_store import MemoryStore, MemoryStoreError
from learning.rule_builder import build_rule
from learning.user_rule_store import UserRuleStore
from utils.runtime_paths import resolve_memory_path


@pytest.fixture(autouse=True)
def isolated_memory(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path / "profile"))
    monkeypatch.delenv("AGENT_DATA_DIR", raising=False)


def test_shared_database_and_selective_clear():
    print("TEST: Learning adapters share one database without clearing each other's data")
    print("EXPECTED: Rules, sender observations and patterns survive reopening; clear affects only its kind")
    rules = UserRuleStore()
    rule_id = rules.add_rule("news@example.test", "MARKETING", "READ")
    SenderCache().learn("News <news@example.test>", False, "MARKETING")
    patterns = PatternCache()
    patterns.learn_pattern("news@example.test", "Total", "", r"Total: \$(\d+\.\d+)", "")

    assert rules.cache_file == patterns.cache_file == SenderCache()._path == resolve_memory_path()
    assert UserRuleStore().get_rule(rule_id)["category"] == "MARKETING"
    assert SenderCache().get("news@example.test") is False
    _, extracted = PatternCache().get("news@example.test", "Total", "Total: $12.34")
    assert extracted.success and extracted.amount == 12.34
    rules.clear()
    assert UserRuleStore().list_rules() == []
    assert SenderCache().get("news@example.test") is False
    assert PatternCache().get_stats()["total_patterns"] == 1
    assert resolve_memory_path().exists()
    print("RESULT: Shared memory persists; clearing rules leaves sender and pattern memory intact")


def test_transaction_rolls_back_all_selected_groups():
    print("TEST: A failed learning operation rolls back all changed record groups")
    print("EXPECTED: Neither rules nor feedback is committed after an exception")
    store = MemoryStore()
    with pytest.raises(RuntimeError, match="interrupted"):
        with store.edit("rules", "feedback") as groups:
            groups["rules"]["rule"] = {"category": "OTHER"}
            groups["feedback"]["message"] = {"rule_id": "rule"}
            raise RuntimeError("interrupted")
    assert store.read("rules") == store.read("feedback") == {}
    with store.edit("rules") as groups:
        groups["rules"]["rule"] = {"category": "OTHER"}
    assert store.read("rules")["rule"]["category"] == "OTHER"
    print("RESULT: Both writes rolled back; subsequent transaction succeeds")


def test_account_scoped_memory():
    print("TEST: Account-scoped learning uses one file with isolated records")
    print("EXPECTED: The same sender may have different decisions in each scope")
    a = UserRuleStore(account_id="a@example.test")
    b = UserRuleStore(account_id="b@example.test")
    a.add_rule("sender@example.test", "MARKETING", "READ")
    b.add_rule("sender@example.test", "OTHER", "KEEP")
    assert a.cache_file == b.cache_file
    assert a.match("sender@example.test", "", "").category == "MARKETING"
    assert b.match("sender@example.test", "", "").category == "OTHER"
    a.clear()
    assert a.list_rules() == []
    assert b.match("sender@example.test", "", "").category == "OTHER"
    assert UserRuleStore().list_rules() == []
    print("RESULT: Decisions and clearing are isolated by account; profile scope is separate")


def test_concurrent_sender_updates_do_not_lose_counts():
    print("TEST: Multiple threads and subprocesses update one sender")
    print("EXPECTED: Every committed observation contributes exactly once")
    store = MemoryStore()
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(lambda _: SenderCache().learn("news@example.test", False), range(20)))
    code = (
        "from gmail.cache_sender import SenderCache\n"
        "for _ in range(10): SenderCache().learn('news@example.test', False)\n"
    )
    workers = [subprocess.Popen([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1])
               for _ in range(2)]
    try:
        assert [worker.wait(timeout=30) for worker in workers] == [0, 0]
    finally:
        for worker in workers:
            if worker.poll() is None:
                worker.terminate()
                worker.wait(timeout=10)
    observed = store.read("senders")["news@example.test"]["seen"]
    assert observed == 40
    print(f"RESULT: {observed} observations retained across threads and processes")


def test_feedback_is_deduplicated_and_corrections_win():
    print("TEST: Repeated teaching of the same email is deduplicated; a correction replaces its outcome")
    print("EXPECTED: One feedback record and one confirmation; model observations cannot replace a user rule")
    store = UserRuleStore()
    inputs = dict(sender="news@example.test", subject="Weekly briefing", body="Distinct headlines", store=store)
    rule_id = build_rule(**inputs, category="MARKETING", action="READ")
    assert build_rule(**inputs, category="MARKETING", action="READ") == rule_id
    assert build_rule(**inputs, category="OTHER", action="KEEP") == rule_id
    SenderCache().learn("news@example.test", False, "MARKETING")
    observed = UserRuleStore().get_rule(rule_id)
    assert observed["category"] == "OTHER" and observed["confirmations"] == 1
    assert len(MemoryStore().read("feedback")) == 1
    assert store.match("news@example.test", "Weekly briefing", "Distinct headlines").action == "KEEP"
    print("RESULT: One confirmation/feedback record; latest user correction remains authoritative")


def test_rule_builder_learns_only_when_called_for_a_correction(monkeypatch):
    learned = []
    monkeypatch.setattr(
        CategoryClassifier, "add_example",
        lambda self, sender, subject, body, category: learned.append((sender, subject, body, category)),
    )
    args = dict(sender="News <news@example.test>", subject="Weekly briefing",
                body="Distinct headlines", category="MARKETING", action="READ")

    build_rule(**args)
    assert learned == []
    build_rule(**args, learn_from_correction=True, raw_sender="news@example.test")
    assert learned == [("news@example.test", "Weekly briefing", "Distinct headlines", "MARKETING")]


def test_learned_templates_survive_restart_without_encryption():
    print("TEST: Learned observations and prompt templates persist without Fernet files")
    print("EXPECTED: Reopening sees three observations and the template, without storing email bodies")
    for _ in range(3):
        PromptLearner().learn_from_email(
            "alerts@bank.example", "FINANCE_BILL", "KEEP", 12.34, "Shop", "2026-12-16",
            "Balance notice", "Private body. Total: $12.34\nMerchant: Shop\nDate: 2026-12-16",
        )
    reopened = PromptLearner()
    template = reopened.get_template("bank.example")
    assert template["total_learned"] == 3
    assert reopened.get_stats()["templates_created"] == 1
    observation = reopened.export_data()["observations"]["bank.example"]
    assert observation["total_emails"] == 3
    assert "sample_bodies" not in observation
    assert "Private body" not in str(observation)
    assert list(resolve_memory_path().parent.rglob("*.enc")) == []
    reopened.clear_learning_data()
    assert reopened.get_template("bank.example") is None
    assert reopened.get_stats()["total_domains"] == 0
    assert reopened.get_stats()["templates_created"] == 0
    print("RESULT: Reopened template has three observations; no body sample or encrypted file retained")


def test_backup_includes_committed_wal_data(tmp_path):
    print("TEST: SQLite-aware backup captures committed learning data")
    print("EXPECTED: Backup reopens with the same records and does not overwrite existing files")
    store = MemoryStore()
    destination = tmp_path / "backup.db"
    with closing(sqlite3.connect(store.path)) as reader:
        reader.execute("SELECT COUNT(*) FROM memory_records").fetchone()
        with store.edit("senders") as groups:
            groups["senders"]["news@example.test"] = {"seen": 7}
        assert Path(f"{store.path}-wal").stat().st_size > 0
        store.backup(destination)
    assert MemoryStore(destination).read("senders") == store.read("senders")
    with pytest.raises(MemoryStoreError, match="Cannot create learning backup"):
        store.backup(destination)
    assert MemoryStore(destination).read("senders")["news@example.test"]["seen"] == 7
    if os.name != "nt":
        assert store.path.stat().st_mode & 0o777 == 0o600
        assert destination.stat().st_mode & 0o777 == 0o600
    print("RESULT: Backup is readable, private, complete, and protected against overwrite")


@pytest.mark.parametrize("damage", ["corrupt-file", "future-schema", "invalid-payload"])
def test_invalid_database_is_not_silently_reset(tmp_path, damage):
    print(f"TEST: Learning storage failure ({damage})")
    print("EXPECTED: Explicit error; database is not silently replaced or reset")
    path = tmp_path / "damaged.db"
    if damage == "corrupt-file":
        path.write_bytes(b"not a SQLite database")
    else:
        MemoryStore(path)
        with sqlite3.connect(path) as connection:
            if damage == "future-schema":
                connection.execute("PRAGMA user_version=999")
            else:
                connection.execute(
                    "INSERT INTO memory_records VALUES (?, ?, ?, ?)",
                    ("profile", "rules", "bad", "[]"),
                )
    before = path.read_bytes()
    with pytest.raises(MemoryStoreError):
        MemoryStore(path).read("rules")
    assert path.read_bytes() == before
    print(f"RESULT: {damage} surfaced as MemoryStoreError; stored bytes preserved")


def test_relative_path_override_uses_home(monkeypatch, tmp_path):
    print("TEST: Learning path follows the existing runtime data override")
    print("EXPECTED: Relative roots resolve against HOME, regardless of current directory")
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", "custom-profile")
    monkeypatch.chdir(tmp_path.parent)
    assert MemoryStore().path == tmp_path / "custom-profile" / "learning" / "memory.db"
    monkeypatch.delenv("GMAIL_AGENT_DATA_DIR")
    monkeypatch.setenv("AGENT_DATA_DIR", "alternate-profile")
    assert MemoryStore().path == tmp_path / "alternate-profile" / "learning" / "memory.db"
    print("RESULT: Both supported overrides resolve through the shared path resolver")


def test_cache_facade_exports_fresh_data_and_clears_all_learning(monkeypatch):
    print("TEST: The existing cache facade exposes the unified learning storage")
    print("EXPECTED: Exports include external writes; clearing learning never deletes the database")
    import gmail.cache_pattern as cp
    import gmail.cache_sender as cs
    import gmail.prompt_learner as pl
    import learning.user_rule_store as urs
    from gmail.cache_manager import CacheManager

    monkeypatch.setattr(cp, "_pattern_cache", None)
    monkeypatch.setattr(cs, "_sender_cache", None)
    monkeypatch.setattr(pl, "_prompt_learner", None)
    monkeypatch.setattr(urs, "_user_rule_store", None)
    manager = CacheManager(settings=None)
    UserRuleStore().add_rule("news@example.test", "OTHER", "KEEP")
    PatternCache().learn_pattern("news@example.test", "Total", "", r"\$(\d+\.\d+)", "")
    PromptLearner().get_or_create_template("example.test", "news@example.test")
    assert len(manager.export_cache("user_rules")) == 1
    assert len(manager.export_cache("patterns")) == 1
    assert "example.test" in manager.export_cache("learning")["templates"]
    assert manager.get_info("user_rules").size == 1
    assert manager.import_cache("senders", {}) is False
    assert all(manager.clear_all().values())
    assert manager.export_cache("patterns") == []
    assert manager.export_cache("learning") == {"observations": {}, "templates": {}}
    assert resolve_memory_path().exists()
    print("RESULT: Facade exports current committed data and clears all learning kinds without deleting memory.db")
