#!/usr/bin/env python3
from __future__ import annotations
"""
One-off migration: bring an EXISTING encrypted config up to the never-auto-READ policy.

Why this exists: the live source of truth for categories is config/categories.enc
(and the LLM-facing fallback prompt is config/fallback.enc). Editing the hardcoded
defaults in code does not change an existing deployment, so this script patches those
two files in place. The enforcement itself (gmail/safety.py) does NOT depend on this
migration - this only keeps the LLM and the category table consistent with it.

What it does (additive; nothing of yours is removed):
  categories.enc
    * adds HEALTHCARE, GOVERNMENT_HEALTH, GOVERNMENT_LEGAL, IDENTITY_CREDIT, FINANCE_TAX,
      FINANCE_BILL_DUE, ACCOUNT_SECURITY, URGENT_ACTION_REQUIRED if missing
    * forces default_action=KEEP on any of them that were set to something else
    * adds them to overrides.force_keep and overrides.never_read, and removes them
      from overrides.force_read
  fallback.enc
    * prepends the "SENSITIVE MAIL" classification guidance (once; idempotent)

Usage (dry-run by default - nothing is written):
    python migrate_never_read_categories.py                  # show what would change
    python migrate_never_read_categories.py --apply          # write (timestamped .bak first)
    python migrate_never_read_categories.py --config-dir path/to/config

The key is read like the rest of the project: ENCRYPTION_KEY (or PROMPT_ENCRYPTION_KEY)
from the secrets vault / environment / config.env.
"""
import argparse
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import yaml
from cryptography.fernet import Fernet

MARKER = "[never-read-policy]"
PROMPT_BLOCK = f"""{MARKER}
SENSITIVE MAIL - classify it into its own category, never into MARKETING or any
auto-read category, even when it looks promotional:
- Government mail of any level (e.g. "Government of Alberta <noreply@health.alberta.ca>")
  -> GOVERNMENT_HEALTH or GOVERNMENT_LEGAL
- Credit bureaus / identity services (e.g. TransUnion, Equifax, Experian) -> IDENTITY_CREDIT
- Patient portals, clinics, labs, health authorities (e.g. MyChart via ahs.ca) -> HEALTHCARE
- Tax, legal and security notices -> FINANCE_TAX, GOVERNMENT_LEGAL, ACCOUNT_SECURITY
Be conservative with "confidence": report below 0.85 whenever you are not clearly sure the
email is harmless. When unsure, prefer OTHER (kept for the user to review).

"""


def load_key() -> bytes:
    try:
        from utils.secrets_vault import get_secret
    except Exception:
        from utils.env_loader import load_project_env
        load_project_env()
        get_secret = lambda name, default=None: os.getenv(name, default)  # noqa: E731
    key = get_secret("ENCRYPTION_KEY") or get_secret("PROMPT_ENCRYPTION_KEY")
    if not key:
        sys.exit("ERROR: no ENCRYPTION_KEY / PROMPT_ENCRYPTION_KEY found (vault, environment or config.env).")
    return key.encode() if isinstance(key, str) else key


def canonical():
    """Single source of truth: the defaults in gmail/category_config.py."""
    from gmail.category_config import CategoryConfig
    cfg = CategoryConfig(config_dir="__no_such_dir__").config
    never_read = list(cfg["overrides"]["never_read"])
    return {name: cfg["categories"][name] for name in never_read}, never_read


def migrate_categories(data: dict, cats: dict, never_read: list):
    changes = []
    data = data if isinstance(data, dict) else {}
    categories = data.setdefault("categories", {})
    overrides = data.setdefault("overrides", {})

    for name, spec in cats.items():
        cur = categories.get(name)
        if cur is None:
            categories[name] = dict(spec)
            changes.append(f"add category {name} (KEEP)")
        elif str(cur.get("default_action", "")).upper() != "KEEP":
            changes.append(f"{name}: default_action {cur.get('default_action')} -> KEEP")
            cur["default_action"], cur["requires_action"] = "KEEP", True

    for key in ("force_keep", "never_read"):
        current = list(overrides.get(key) or [])
        missing = [n for n in never_read if n not in current]
        if missing:
            overrides[key] = current + missing
            changes.append(f"overrides.{key}: add {', '.join(missing)}")

    force_read = list(overrides.get("force_read") or [])
    bad = [n for n in force_read if n in never_read]
    if bad:
        overrides["force_read"] = [n for n in force_read if n not in never_read]
        changes.append(f"overrides.force_read: remove {', '.join(bad)}")
    return data, changes


def backup(path: Path) -> Path:
    dest = path.with_name(f"{path.name}.bak-{datetime.now():%Y%m%d-%H%M%S}")
    shutil.copy2(path, dest)
    return dest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config-dir", default="config")
    ap.add_argument("--apply", action="store_true", help="write changes (default: dry-run)")
    args = ap.parse_args(argv)

    cfg_dir = Path(args.config_dir)
    fernet = Fernet(load_key())
    cats, never_read = canonical()
    planned = []  # (path, new_bytes, [changes])

    cat_path = cfg_dir / "categories.enc"
    if cat_path.exists():
        data = yaml.safe_load(fernet.decrypt(cat_path.read_bytes()).decode("utf-8")) or {}
        data, changes = migrate_categories(data, cats, never_read)
        if changes:
            text = yaml.safe_dump(data, default_flow_style=False, sort_keys=False, allow_unicode=True)
            planned.append((cat_path, fernet.encrypt(text.encode("utf-8")), changes))
    else:
        print(f"- {cat_path} not found: skipped (PromptManager will create it from the updated defaults)")

    fb_path = cfg_dir / "fallback.enc"
    if fb_path.exists():
        text = fernet.decrypt(fb_path.read_bytes()).decode("utf-8")
        if MARKER in text:
            pass
        elif text.lstrip().startswith("{"):
            print(f"- {fb_path} looks like JSON, not a natural-language prompt: skipped (edit it by hand)")
        else:
            planned.append((fb_path, fernet.encrypt((PROMPT_BLOCK + text).encode("utf-8")),
                            ["prepend SENSITIVE MAIL guidance"]))
    else:
        print(f"- {fb_path} not found: skipped")

    if not planned:
        print("Nothing to change - config already matches the never-read policy.")
        return 0

    for path, _blob, changes in planned:
        print(f"{path}:")
        for c in changes:
            print(f"    • {c}")

    if not args.apply:
        print("\nDry-run only. Re-run with --apply to write (a timestamped .bak is made first).")
        return 0

    for path, blob, _changes in planned:
        print(f"backup -> {backup(path)}")
        path.write_bytes(blob)
        print(f"wrote  -> {path}")
    print("\nDone. Restart the agent so PromptManager reloads the config.")
    return 0


if __name__ == "__main__":
    sys.exit(main())