from __future__ import annotations
# gmail/prompt_loader.py
"""
Small file helpers for prompts.

There is intentionally NO built-in prompt text here. The single source of truth for the LLM
prompt is config/prompt_template.enc (encrypted with the same key as categories.enc), whose {{CATEGORIES}} section is compiled from
secret/categories.yaml by scripts/encrypt_category.py into config/fallback.enc.
"""

import json
from typing import Dict, List


def load_prompt_from_file(file_path: str) -> str:
    """Load prompt content from file."""
    with open(file_path, 'r', encoding='utf-8') as f:
        return f.read()


def load_examples_from_file(file_path: str) -> List[Dict]:
    """Load examples from JSON file."""
    with open(file_path, 'r', encoding='utf-8') as f:
        return json.load(f)
