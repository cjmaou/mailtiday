#!/usr/bin/env python3
"""Add the "categories" scope to config/100.json .. 700.json bank templates.

Bank templates only apply to emails classified into one of their "categories"
(defaulted from overrides.generate_categories in secret/categories.yaml). This
adds the field if missing and verifies the plaintext round trip. Only "categories" is added;
"targets" and every other field are left untouched. Dry run unless --apply is given.

    python scripts/add_template_categories.py            # dry run
    python scripts/add_template_categories.py --apply
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gmail.prompt_loader import ensure_prompt_writable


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

    if args.apply:
        ensure_prompt_writable(ROOT / "config")

    for number in range(100, 800, 100):
        path = ROOT / "config" / f"{number}.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        updated = dict(original)
        updated.setdefault("categories", list(default_categories))
        print(f"{number}: {original['name']}: categories {original.get('categories')} -> {updated['categories']}")
        if not args.apply:
            continue
        path.write_text(json.dumps(updated, indent=2), encoding="utf-8")
        reread = json.loads(path.read_text(encoding="utf-8"))
        assert reread == updated, f"round trip mismatch for {path.name}"
        assert {k: v for k, v in reread.items() if k != "categories"} == {
            k: v for k, v in original.items() if k != "categories"
        }, f"fields other than categories changed in {path.name}"
    return 0


if __name__ == "__main__":
    sys.exit(main())
