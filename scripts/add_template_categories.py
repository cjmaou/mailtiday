#!/usr/bin/env python3
"""Add the "categories" scope to config/100.enc .. 700.enc bank templates.

Bank templates only apply to emails classified into one of their "categories"
(defaulted from overrides.generate_categories in secret/categories.yaml). This decrypts each template with the project's
ENCRYPTION_KEY (env / config.env / OS vault), adds the field if missing, re-encrypts
with the same Fernet key and verifies the round trip. Only "categories" is added;
"targets" and every other field are left untouched. Dry run unless --apply is given.

    python scripts/add_template_categories.py            # dry run
    python scripts/add_template_categories.py --apply
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Optional

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cryptography.fernet import Fernet  # noqa: E402

from utils.env_loader import load_project_env  # noqa: E402

def resolve_key() -> Optional[str]:
    load_project_env()
    key = (os.environ.get("ENCRYPTION_KEY") or "").strip()
    if key:
        return key
    from utils.secrets_vault import get_secret

    return (get_secret("ENCRYPTION_KEY") or "").strip() or None


def main() -> int:
    try:
        policy = yaml.safe_load((ROOT / "secret" / "categories.yaml").read_text(encoding="utf-8"))
        default_categories = policy["overrides"]["generate_categories"]
        if not isinstance(default_categories, list) or not default_categories:
            raise ValueError("overrides.generate_categories must be a non-empty list")
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        print(f"Cannot load receipt categories from secret/categories.yaml: {exc}")
        return 1
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    key = resolve_key()
    if not key:
        print("ENCRYPTION_KEY not found in env, config.env or the OS vault.")
        return 2
    cipher = Fernet(key.encode())

    for number in range(100, 800, 100):
        path = ROOT / "config" / f"{number}.enc"
        original = json.loads(cipher.decrypt(path.read_bytes()).decode("utf-8"))
        updated = dict(original)
        updated.setdefault("categories", list(default_categories))
        print(f"{number}: {original['name']}: categories {original.get('categories')} -> {updated['categories']}")
        if not args.apply:
            continue
        path.write_bytes(cipher.encrypt(json.dumps(updated).encode("utf-8")))
        reread = json.loads(cipher.decrypt(path.read_bytes()).decode("utf-8"))
        assert reread == updated, f"round trip mismatch for {path.name}"
        assert {k: v for k, v in reread.items() if k != "categories"} == {
            k: v for k, v in original.items() if k != "categories"
        }, f"fields other than categories changed in {path.name}"
    return 0


if __name__ == "__main__":
    sys.exit(main())
