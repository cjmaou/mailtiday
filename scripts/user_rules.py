#!/usr/bin/env python3
"""Maintain user-taught rules. All operations that write require --execute."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from learning.memory_store import MemoryStore, MemoryStoreError
from learning.user_rule_store import UserRuleStore

RULE_KINDS = ("rules", "rule_stats", "feedback")
DEFAULT_BACKUP_NAME = "memory-backup.db"
DEFAULT_SAFETY_BACKUP_NAME = "memory-before-restore.db"


def new_backup_path(path: Path, source: Path) -> Path:
    destination = path.expanduser().resolve()
    if destination == source.resolve():
        raise ValueError("Backup destination must differ from the database")
    if destination.exists():
        raise ValueError(f"Backup destination already exists: {destination}")
    if not destination.parent.is_dir():
        raise ValueError(f"Backup parent directory does not exist: {destination.parent}")
    return destination


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, epilog=(
        "Stop the agent before maintenance. Set the same data directory as the agent; "
        "the default scope is profile. Backups contain ALL learning data and account scopes."
    ))
    p.add_argument("--data-dir", help="Agent data directory (overrides GMAIL_AGENT_DATA_DIR)")
    p.add_argument("--account", default="profile", help="Memory scope (default: profile)")
    p.add_argument("--execute", "--excecute", action="store_true", help="Perform the requested write")
    commands = p.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="List rules in the selected scope")
    update = commands.add_parser("update", help="Change one rule's category and/or action")
    update.add_argument("rule_id")
    update.add_argument("--category", help="Configured category name")
    update.add_argument("--action", type=str.upper, choices=("READ", "KEEP", "GENERATE"))
    backup = commands.add_parser("backup", help="Back up the entire learning database")
    backup.add_argument("destination", type=Path, nargs="?",
                        help="New backup file (default: <data-dir>/learning/memory-backup.db)")
    restore = commands.add_parser("restore", help="Restore rules, statistics and feedback from a backup")
    restore.add_argument("source", type=Path, nargs="?",
                         help="Existing backup (default: <data-dir>/learning/memory-backup.db)")
    restore.add_argument("--safety-backup", type=Path,
                         help="New safety backup path (default: <data-dir>/learning/memory-before-restore.db)")
    restore.add_argument("--allow-empty", action="store_true",
                         help="Allow a backup with no rules in the selected scope to replace current rules")
    commands.add_parser("clear", help="Clear rules, rule statistics and feedback for this scope")
    for sub in (update, backup, restore, commands.choices["clear"]):
        sub.add_argument("--execute", "--excecute", action="store_true", default=argparse.SUPPRESS,
                         help="Perform the requested write")
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.data_dir:
        os.environ["GMAIL_AGENT_DATA_DIR"] = args.data_dir
    try:
        memory = MemoryStore(account_id=args.account, read_only=True)
        rules = memory.read("rules")
        print(f"Database: {memory.path}\nScope: {args.account}")

        if args.command == "list":
            print(json.dumps(list(rules.values()), indent=2, ensure_ascii=False))
            print(f"Total: {len(rules)}")
            return 0

        prefix = "EXECUTE" if args.execute else "DRY-RUN"
        if args.command == "backup":
            destination = new_backup_path(args.destination or memory.path.with_name(DEFAULT_BACKUP_NAME), memory.path)
            print(f"[{prefix}] Back up the entire database, including every scope, to {destination}")
            if args.execute:
                memory.backup(destination)
        elif args.command == "restore":
            source_path = (args.source or memory.path.with_name(DEFAULT_BACKUP_NAME)).expanduser().resolve()
            if source_path == memory.path.resolve() or (
                source_path.exists() and os.path.samefile(source_path, memory.path)
            ):
                raise ValueError("Restore source must differ from the current database")
            source = MemoryStore(source_path, account_id=args.account, read_only=True)
            saved = source.read_many(*RULE_KINDS)
            for rule_id, rule in saved["rules"].items():
                if (rule.get("rule_id") != rule_id or not isinstance(rule.get("category"), str)
                        or not rule["category"].strip() or not isinstance(rule.get("action"), str)
                        or not rule["action"].strip()):
                    raise ValueError(f"Invalid rule record in backup: {rule_id}")
            if not saved["rules"] and not args.allow_empty:
                raise ValueError("Backup has no rules in this scope; use --allow-empty to restore an empty rule set")
            safety = new_backup_path(args.safety_backup or memory.path.with_name(DEFAULT_SAFETY_BACKUP_NAME),
                                     memory.path)
            if safety == source_path:
                raise ValueError("Safety backup must differ from restore source")
            print(f"[{prefix}] Restore from: {source.path}")
            print(f"[{prefix}] Replace {len(rules)} current rules with {len(saved['rules'])} backup rules; "
                  "replace rule statistics and feedback in this scope")
            print(f"[{prefix}] Back up the entire current database to: {safety}")
            if args.execute:
                memory.backup(safety)
                print(f"Safety backup created: {safety}")
                writable = MemoryStore(account_id=args.account)
                with writable.edit(*RULE_KINDS) as groups:
                    for kind in RULE_KINDS:
                        groups[kind].clear()
                        groups[kind].update(saved[kind])
                print("Restore completed. The safety backup contains all learning data and scopes.")
        elif args.command == "clear":
            print(f"[{prefix}] Clear {len(rules)} rules and all rule statistics and feedback in scope {args.account!r}")
            if args.execute:
                UserRuleStore(account_id=args.account).clear()
        else:
            if not args.category and not args.action:
                raise ValueError("Specify --category and/or --action")
            current = rules.get(args.rule_id)
            if current is None:
                raise ValueError(f"Rule not found: {args.rule_id}")
            from gmail.category_config import CategoryConfig
            config = CategoryConfig(str(ROOT / "config"))
            category = (args.category or current.get("category") or "").strip().upper()
            if category not in config.get_categories():
                raise ValueError(f"Unknown configured category: {category}")
            action = args.action or (config.get_default_action(category) if args.category else current.get("action"))
            if action not in ("READ", "KEEP", "GENERATE"):
                raise ValueError(f"Unsupported rule action: {action}")
            forced = config.get_forced_action(category)
            if forced and action != forced:
                raise ValueError(f"Category policy forces {category} to {forced}")
            if config.get_default_action(category) == "GENERATE" and action != "GENERATE":
                raise ValueError(f"Category policy requires {category} to GENERATE")
            if action == "GENERATE" and config.get_default_action(category) != "GENERATE":
                raise ValueError(f"Category policy does not allow {category} to GENERATE")
            print(f"[{prefix}] Update {args.rule_id}: {current.get('category')}/{current.get('action')} -> {category}/{action}")
            if current.get("auto_promoted"):
                print("This rule is an inactive suggestion; updating it does not activate it.")
            if args.execute:
                UserRuleStore(account_id=args.account).update_rule(
                    args.rule_id, category=category, action=action, expected=current)
        if not args.execute:
            print("No changes made. Add --execute to perform this operation.")
        return 0
    except (MemoryStoreError, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())