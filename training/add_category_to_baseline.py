#!/usr/bin/env python3
"""Append labeled category examples to the public training baseline.

Dry-run is the default. Pass --execute to back up and update the baseline.
"""
from __future__ import annotations

import argparse
import csv
import re
import shutil
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path

FIELDS = ("sender", "subject", "body", "category")


def read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError(f"{path}: missing CSV header")
        rows = [
            {str(key).strip().lower(): (value or "").strip() for key, value in row.items() if key}
            for row in reader
        ]
        return [field.strip().lower() for field in reader.fieldnames], rows


def row_key(row: dict[str, str]) -> tuple[str, str]:
    return tuple(re.sub(r"\W+", " ", row.get(field, "").lower()).strip() for field in ("subject", "body"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Add labeled examples to the pristine training baseline.")
    parser.add_argument("--base", type=Path, default=Path("training/public_emails.csv"))
    parser.add_argument("--category", required=True, help="Category label to add")
    parser.add_argument("--source", type=Path, action="append", required=True, help="Source CSV; repeat for multiple files")
    parser.add_argument("--execute", action="store_true", help="Back up and update the baseline (default: dry-run)")
    args = parser.parse_args()

    base_fields, base_rows = read_rows(args.base)
    if not all(field in base_fields for field in FIELDS):
        raise SystemExit(f"{args.base}: expected columns {', '.join(FIELDS)}")

    seen: dict[tuple[str, str], str] = {}
    for row in base_rows:
        key = row_key(row)
        if key in seen and seen[key] != row.get("category", ""):
            raise SystemExit(f"Baseline already has conflicting duplicate labels: {row.get('subject', '')!r}")
        seen[key] = row.get("category", "")

    additions: list[dict[str, str]] = []
    skipped = 0
    for source in args.source:
        source_fields, source_rows = read_rows(source)
        if not {"subject", "body", "category"}.issubset(source_fields):
            raise SystemExit(f"{source}: expected subject, body, and category columns")
        if not ({"sender", "from"} & set(source_fields)):
            raise SystemExit(f"{source}: expected a sender or from column")
        for row in source_rows:
            label = row.get("category", "").strip()
            if label != args.category:
                raise SystemExit(f"{source}: expected only {args.category!r}; found {label!r} on {row.get('subject', '')!r}")
            if not row.get("subject") or not row.get("body"):
                raise SystemExit(f"{source}: blank subject or body on a {args.category} row")
            item = {
                "sender": row.get("sender") or row.get("from", ""),
                "subject": row["subject"],
                "body": row["body"],
                "category": label,
            }
            key = row_key(item)
            existing_label = seen.get(key)
            if existing_label is not None:
                if existing_label != label:
                    raise SystemExit(f"Label conflict for {item['subject']!r}: baseline={existing_label}, source={label}")
                skipped += 1
                continue
            seen[key] = label
            additions.append(item)

    print(f"Category: {args.category}")
    print(f"Source files: {len(args.source)}; source rows checked: {sum(len(read_rows(p)[1]) for p in args.source)}")
    print(f"Rows to add: {len(additions)}; same-label duplicates skipped: {skipped}")
    print(f"Baseline rows after update: {len(base_rows) + len(additions)}")
    if not args.execute:
        print("Dry run only. Pass --execute to back up and update the baseline.")
        return

    backup = args.base.with_name(f"{args.base.name}.bak.{datetime.now():%Y%m%d-%H%M%S-%f}")
    shutil.copy2(args.base, backup)
    output_rows = base_rows + additions
    with tempfile.NamedTemporaryFile("w", newline="", encoding="utf-8", dir=args.base.parent, delete=False) as handle:
        temp_path = Path(handle.name)
        writer = csv.DictWriter(handle, fieldnames=base_fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(output_rows)
        handle.flush()
    temp_path.replace(args.base)
    print(f"Updated baseline: {args.base}")
    print(f"Backup: {backup}")
    print(f"Added by category: {dict(Counter(row['category'] for row in additions))}")


if __name__ == "__main__":
    main()
