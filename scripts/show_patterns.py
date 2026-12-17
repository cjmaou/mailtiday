#!/usr/bin/env python3
"""Display extraction patterns from the shared learning database."""
from __future__ import annotations

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gmail.cache_pattern import PatternCache


def main() -> None:
    cache = PatternCache()
    print(json.dumps({
        "database": str(cache.cache_file),
        "patterns": cache.export_patterns(),
        "stats": cache.get_stats(),
    }, indent=2))


if __name__ == "__main__":
    main()
