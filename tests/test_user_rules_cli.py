from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from learning.memory_store import MemoryStore, MemoryStoreError
from learning.rule_builder import build_rule
from learning.user_rule_store import UserRuleStore

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "user_rules.py"


@pytest.fixture
def profile(monkeypatch, tmp_path):
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path / "profile"))
    monkeypatch.delenv("AGENT_DATA_DIR", raising=False)
    monkeypatch.delenv("GMAIL_PROJ_CONFIG_CATEGORIES", raising=False)
    monkeypatch.delenv("GMAIL_AGENT_COMPILED", raising=False)
    return tmp_path / "profile"


def cli(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=ROOT.parent,
                          env=os.environ.copy(), text=True, capture_output=True)


def test_missing_database_does_not_create_any_files(profile):
    result = cli("list")
    assert result.returncode == 1
    assert "does not exist" in result.stderr
    assert not profile.exists()


def test_list_and_update_dry_run_and_execute(profile):
    store = UserRuleStore()
    rule_id = build_rule("news@example.test", "Weekly briefing", "Distinct headlines",
                         "MARKETING", "READ", store=store)
    assert rule_id in cli("list").stdout
    result = cli("update", rule_id, "--category", "GOVERNMENT")
    assert result.returncode == 0, result.stderr
    assert "DRY-RUN" in result.stdout and "GOVERNMENT/KEEP" in result.stdout
    assert store.get_rule(rule_id)["category"] == "MARKETING"
    result = cli("--execute", "update", rule_id, "--category", "GOVERNMENT")
    assert result.returncode == 0, result.stderr
    assert store.get_rule(rule_id)["category"] == "GOVERNMENT"
    assert store.get_rule(rule_id)["action"] == "KEEP"
    assert next(iter(MemoryStore().read("feedback").values()))["category"] == "GOVERNMENT"


def test_invalid_update_rejected_without_writes(profile):
    store = UserRuleStore()
    rule_id = store.add_rule("sender@example.test", "MARKETING", "READ")
    for args in (("--category", "NOT_A_CATEGORY"), ("--category", "GOVERNMENT", "--action", "READ"),
                 ("--category", "GOVERNMENT", "--action", "GENERATE")):
        result = cli("update", rule_id, *args, "--execute")
        assert result.returncode == 1
        assert store.get_rule(rule_id)["category"] == "MARKETING"
    assert cli("update", "missing", "--action", "KEEP").returncode == 1


def test_backup_and_clear_are_opt_in_and_scoped(profile, tmp_path):
    profile_store = UserRuleStore()
    profile_store.add_rule("a@example.test", "MARKETING", "READ")
    other_store = UserRuleStore(account_id="other")
    other_store.add_rule("b@example.test", "GOVERNMENT", "KEEP")
    with MemoryStore().edit("senders") as groups:
        groups["senders"]["a"] = {"seen": 1}
    dest = tmp_path / "snapshot.db"
    assert cli("backup", str(dest)).returncode == 0
    assert not dest.exists()
    assert cli("backup", str(dest), "--excecute").returncode == 0
    assert len(MemoryStore(dest, account_id="other", read_only=True).read("rules")) == 1
    assert cli("backup", str(dest), "--execute").returncode == 1
    assert cli("clear").returncode == 0
    assert len(profile_store.list_rules()) == 1
    assert cli("clear", "--execute").returncode == 0
    assert profile_store.list_rules() == []
    assert len(other_store.list_rules()) == 1
    assert MemoryStore().read("senders") == {"a": {"seen": 1}}
    assert len(MemoryStore(dest, read_only=True).read("rules")) == 1


def test_scope_and_explicit_data_dir(profile, tmp_path):
    UserRuleStore(account_id="other").add_rule("b@example.test", "GOVERNMENT", "KEEP")
    result = cli("--data-dir", str(profile), "--account", "other", "list")
    assert result.returncode == 0 and "b@example.test" in result.stdout
    assert cli("--data-dir", str(profile), "--account", "other", "clear", "--execute").returncode == 0
    assert UserRuleStore(account_id="other").list_rules() == []


def test_read_only_and_stale_update_are_rejected(profile):
    store = UserRuleStore()
    rule_id = store.add_rule("a@example.test", "MARKETING", "READ")
    before = store.get_rule(rule_id)
    store.update_rule(rule_id, category="GOVERNMENT", action="KEEP")
    with pytest.raises(MemoryStoreError, match="changed since preview"):
        store.update_rule(rule_id, category="MARKETING", action="READ", expected=before)
    with pytest.raises(MemoryStoreError, match="read-only"):
        MemoryStore(read_only=True).clear("rules")


def test_read_only_backup_captures_wal(profile, tmp_path):
    store = UserRuleStore()
    with closing(sqlite3.connect(store.cache_file)) as reader:
        reader.execute("SELECT count(*) FROM memory_records").fetchone()
        rule_id = store.add_rule("a@example.test", "MARKETING", "READ")
        assert Path(f"{store.cache_file}-wal").stat().st_size > 0
        destination = tmp_path / "wal-backup.db"
        result = cli("backup", str(destination), "--execute")
        assert result.returncode == 0, result.stderr
        assert rule_id in MemoryStore(destination, read_only=True).read("rules")


def test_outcome_update_invalidates_sender_wide_suggestion(profile):
    store = UserRuleStore()
    ids = [build_rule("news@example.test", subject, "Useful distinct material", "MARKETING", "READ", store=store)
           for subject in ("Weekly briefing", "Monthly digest", "Special bulletin")]
    assert any(rule.get("auto_promoted") for rule in store.list_rules())
    store.update_rule(ids[0], category="GOVERNMENT", action="KEEP")
    assert not any(rule.get("auto_promoted") for rule in store.list_rules())
    assert len(store.list_rules()) == 3


def test_restore_preview_and_execution_replace_only_selected_rule_groups(profile, tmp_path):
    store = UserRuleStore()
    first = build_rule("a@example.test", "Weekly briefing", "Distinct headlines", "MARKETING", "READ", store=store)
    original = MemoryStore().read_many("rules", "rule_stats", "feedback")
    other = UserRuleStore(account_id="other")
    other_id = other.add_rule("other@example.test", "GOVERNMENT", "KEEP")
    backup = tmp_path / "source.db"
    MemoryStore(read_only=True).backup(backup)
    store.clear()
    later = store.add_rule("later@example.test", "GOVERNMENT", "KEEP")
    with MemoryStore().edit("senders") as groups:
        groups["senders"]["keep"] = {"seen": 2}
    safety = tmp_path / "safety.db"
    preview = cli("restore", str(backup), "--safety-backup", str(safety))
    assert preview.returncode == 0, preview.stderr
    assert "DRY-RUN" in preview.stdout and not safety.exists()
    assert store.get_rule(later)["sender_pattern"] == "later@example.test"
    result = cli("restore", str(backup), "--safety-backup", str(safety), "--execute")
    assert result.returncode == 0, result.stderr
    assert MemoryStore().read_many("rules", "rule_stats", "feedback") == original
    assert other.get_rule(other_id) is not None
    assert MemoryStore().read("senders") == {"keep": {"seen": 2}}
    assert MemoryStore(safety, read_only=True).read("rules")[later]["sender_pattern"] == "later@example.test"
    assert cli("restore", str(backup), "--safety-backup", str(safety), "--execute").returncode == 1


def test_restore_other_scope_and_empty_guard(profile, tmp_path):
    store = UserRuleStore(account_id="other")
    rule_id = store.add_rule("other@example.test", "GOVERNMENT", "KEEP")
    backup = tmp_path / "source.db"
    MemoryStore(read_only=True).backup(backup)
    store.clear()
    safety = tmp_path / "safety.db"
    result = cli("--account", "other", "restore", str(backup), "--safety-backup", str(safety), "--execute")
    assert result.returncode == 0, result.stderr
    assert store.get_rule(rule_id) is not None
    empty = tmp_path / "empty.db"
    MemoryStore(empty)
    safety2 = tmp_path / "safety2.db"
    args = ("--account", "other", "restore", str(empty), "--safety-backup", str(safety2), "--execute")
    assert cli(*args).returncode == 1
    assert store.get_rule(rule_id) is not None and not safety2.exists()
    result = cli(*args, "--allow-empty")
    assert result.returncode == 0, result.stderr
    assert store.list_rules() == []


def test_restore_rejects_bad_sources_and_preserves_target(profile, tmp_path):
    store = UserRuleStore()
    rule_id = store.add_rule("a@example.test", "MARKETING", "READ")
    safety = tmp_path / "safety.db"
    assert cli("restore", str(tmp_path / "missing.db"), "--safety-backup", str(safety), "--execute").returncode == 1
    assert cli("restore", str(store.cache_file), "--safety-backup", str(safety), "--execute").returncode == 1
    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"not a database")
    assert cli("restore", str(corrupt), "--safety-backup", str(safety), "--execute").returncode == 1
    invalid = tmp_path / "invalid.db"
    bad = MemoryStore(invalid)
    with bad.edit("rules") as groups:
        groups["rules"]["broken"] = {"category": "MARKETING", "action": "READ"}
    assert cli("restore", str(invalid), "--safety-backup", str(safety), "--execute").returncode == 1
    assert not safety.exists()
    assert store.get_rule(rule_id) is not None


def test_restore_failure_after_safety_backup_preserves_current_rules(profile, tmp_path, monkeypatch):
    from scripts import user_rules

    store = UserRuleStore()
    store.add_rule("source@example.test", "MARKETING", "READ")
    source = tmp_path / "source.db"
    MemoryStore(read_only=True).backup(source)
    store.clear()
    current_id = store.add_rule("current@example.test", "GOVERNMENT", "KEEP")
    safety = tmp_path / "safety.db"

    def fail_edit(self, *kinds):
        raise MemoryStoreError("simulated write failure")

    monkeypatch.setattr(MemoryStore, "edit", fail_edit)
    assert user_rules.main(["restore", str(source), "--safety-backup", str(safety), "--execute"]) == 1
    assert MemoryStore(read_only=True).read("rules")[current_id]["sender_pattern"] == "current@example.test"
    assert MemoryStore(safety, read_only=True).read("rules")[current_id]["sender_pattern"] == "current@example.test"


def test_default_backup_and_restore_share_data_dir_and_do_not_overwrite(profile):
    store = UserRuleStore()
    store.add_rule("source@example.test", "MARKETING", "READ")
    backup = profile / "learning" / "memory-backup.db"
    safety = profile / "learning" / "memory-before-restore.db"

    preview = cli("--data-dir", str(profile), "backup")
    assert preview.returncode == 0 and str(backup) in preview.stdout
    assert not backup.exists()
    assert cli("--data-dir", str(profile), "backup", "--execute").returncode == 0
    assert backup.exists()
    assert cli("--data-dir", str(profile), "backup", "--execute").returncode == 1

    store.clear()
    store.add_rule("current@example.test", "GOVERNMENT", "KEEP")
    preview = cli("--data-dir", str(profile), "restore")
    assert preview.returncode == 0, preview.stderr
    assert str(backup) in preview.stdout and str(safety) in preview.stdout
    assert not safety.exists()
    assert store.list_rules()[0]["sender_pattern"] == "current@example.test"
    result = cli("--data-dir", str(profile), "restore", "--execute")
    assert result.returncode == 0, result.stderr
    assert store.list_rules()[0]["sender_pattern"] == "source@example.test"
    assert next(iter(MemoryStore(safety, read_only=True).read("rules").values()))["sender_pattern"] == "current@example.test"
    assert cli("--data-dir", str(profile), "restore", "--execute").returncode == 1
    assert store.list_rules()[0]["sender_pattern"] == "source@example.test"