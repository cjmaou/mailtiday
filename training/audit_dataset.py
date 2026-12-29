from __future__ import annotations

import argparse
import csv
from collections import Counter, defaultdict
from pathlib import Path


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def main() -> None:
    ap = argparse.ArgumentParser(description="Audit row counts, drops, and duplicates.")
    ap.add_argument("--base", type=Path, default=Path("gmail/public_emails.csv"))
    ap.add_argument("--augmented", type=Path, default=Path("training/public_emails_augmented.csv"))
    ap.add_argument("--drop", nargs="*", default=["NEEDS_REVIEW"])
    args = ap.parse_args()

    for label, p in [("base", args.base), ("augmented", args.augmented)]:
        if not p.exists():
            print(f"[MISSING] {label}: {p}")
            continue
        rows = load_csv(p)
        cats = Counter((r.get("category") or "").strip() for r in rows)
        dropped = sum(cats[c] for c in args.drop)

        by_exact = defaultdict(list)
        for idx, r in enumerate(rows, start=2):
            key = ((r.get("subject") or ""), (r.get("body") or ""))
            by_exact[key].append((idx, (r.get("category") or "").strip()))

        dup_rows = sum(len(v) - 1 for v in by_exact.values() if len(v) > 1)
        conflict_keys = {
            k: sorted({c for _, c in v})
            for k, v in by_exact.items()
            if len({c for _, c in v}) > 1
        }
        dropped_unique = sum(
            1
            for _, v in by_exact.items()
            if len({c for _, c in v}) == 1 and v[0][1] in args.drop
        )

        print(f"=== {label}: {p} ===")
        print(f"  raw_rows={len(rows)}  dropped({args.drop})={dropped}  exact_dup_extra_rows={dup_rows}")
        print(f"  unique_(subject,body)_keys={len(by_exact)}  label_conflict_keys={len(conflict_keys)}")
        print(f"  remaining_after_drop_and_dedup_est={len(by_exact) - dropped_unique}")
        print(f"  categories={dict(cats)}")
        for k, labels in list(conflict_keys.items())[:5]:
            print(f"    CONFLICT {labels}: subject={k[0]!r}")


if __name__ == "__main__":
    main()