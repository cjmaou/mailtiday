#!/usr/bin/env python3
"""Load a development classification prompt; signed deployments must use signed bundles."""
from __future__ import annotations

import argparse
from datetime import datetime
import logging
from pathlib import Path
import sys

project_root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project_root))

from gmail.prompt_secure import PromptSecure

logger = logging.getLogger(__name__)


def load_prompts_from_file(prompt_file_path: Path) -> dict:
    return {
        "system_prompt": prompt_file_path.read_text(encoding="utf-8"),
        "version": "3.0",
        "last_updated": datetime.now().isoformat(),
    }


def save_to_config(prompt_data: dict, config_dir: Path) -> bool:
    try:
        PromptSecure(str(config_dir)).load_prompts(prompt_data)
        return True
    except (OSError, ValueError, RuntimeError) as exc:
        logger.error("Failed to save development prompt: %s", exc)
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt_file", type=Path, nargs="?", default=project_root / "config" / "prompt_new.txt")
    parser.add_argument("--config-dir", type=Path, default=project_root / "config")
    args = parser.parse_args()
    data = load_prompts_from_file(args.prompt_file)
    if not save_to_config(data, args.config_dir):
        raise SystemExit(1)
    restored = PromptSecure(str(args.config_dir)).get_prompt()
    if restored != data["system_prompt"]:
        raise RuntimeError("Prompt read-back verification failed")
    print(f"RESULT: Saved and verified plaintext prompt at {args.config_dir / 'classification_prompt.txt'}")


if __name__ == "__main__":
    main()
