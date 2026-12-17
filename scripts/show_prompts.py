#!/usr/bin/env python3
"""Display the active plaintext prompt resources without accessing credentials."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gmail.prompt_manager import PromptManager


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-dir", type=Path, default=ROOT / "config")
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args()
    manager = PromptManager(str(args.config_dir))
    data = manager.get_stats() if args.summary else {
        "categories": manager.get_categories(),
        "templates": manager.get_all_templates(),
        "classification": manager.get_classification_prompt(),
    }
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
