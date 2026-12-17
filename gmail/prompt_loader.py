from __future__ import annotations
# gmail/prompt_loader.py
"""
Small file helpers for prompts.

There is intentionally NO built-in prompt text here. The single source of truth for the LLM
prompt is config/prompt_template.txt, whose {{CATEGORIES}} section is compiled from
secret/categories.yaml by scripts/build_prompts.py into config/classification_prompt.txt.
"""

import json
import os
from pathlib import Path
from typing import Dict, List


def ensure_prompt_writable(config_dir: Path) -> None:
    from utils.resource_bundle import MANIFEST_NAME
    if os.getenv("GMAIL_AGENT_COMPILED") == "1" or (config_dir / MANIFEST_NAME).exists():
        raise RuntimeError("Signed prompt resources are read-only; install a signed resource bundle to update them.")


def load_prompt_from_file(file_path: str) -> str:
    """Load prompt content from file."""
    with open(file_path, 'r', encoding='utf-8') as f:
        return f.read()


def load_examples_from_file(file_path: str) -> List[Dict]:
    """Load examples from JSON file."""
    with open(file_path, 'r', encoding='utf-8') as f:
        return json.load(f)
