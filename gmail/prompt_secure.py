from __future__ import annotations

from datetime import datetime
import logging
import os
from pathlib import Path

from gmail.prompt_loader import ensure_prompt_writable

logger = logging.getLogger(__name__)


class PromptSecure:
    """Compatibility facade for the plaintext classification prompt, not encryption."""

    def __init__(self, config_dir: str = "config"):
        self.config_dir = Path(config_dir)
        self.cache_file = self.config_dir / "classification_prompt.txt"
        self._cache: dict = {}
        self._load_cache()

    def _load_cache(self):
        if os.getenv("GMAIL_AGENT_COMPILED") == "1":
            from utils.resource_bundle import validate_resource_directory
            validate_resource_directory(self.config_dir)
        if not self.cache_file.exists():
            logger.warning("Prompt file not found: %s", self.cache_file)
            self._cache = {}
            return
        self._cache = {
            "system_prompt": self.cache_file.read_text(encoding="utf-8"),
            "version": "3.0",
            "last_updated": self._get_file_timestamp(),
        }

    def _get_file_timestamp(self) -> str:
        if self.cache_file.exists():
            return datetime.fromtimestamp(self.cache_file.stat().st_mtime).isoformat()
        return "unknown"

    def load_prompts(self, prompt_data: dict):
        prompt = prompt_data.get("system_prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("system_prompt must be nonempty text")
        ensure_prompt_writable(self.config_dir)
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.cache_file.write_text(prompt, encoding="utf-8")
        self._cache = dict(prompt_data)

    def get_prompt(self) -> str | None:
        return self._cache.get("system_prompt")

    def get_version(self) -> str:
        return self._cache.get("version", "unknown")

    def get_last_updated(self) -> str:
        return self._cache.get("last_updated", "unknown")

    def clear(self):
        ensure_prompt_writable(self.config_dir)
        self.cache_file.unlink(missing_ok=True)
        self._cache = {}

    def get_stats(self) -> dict:
        prompt = self.get_prompt()
        return {
            "cache_file": str(self.cache_file),
            "config_dir": str(self.config_dir),
            "exists": self.cache_file.exists(),
            "has_prompt": bool(prompt),
            "prompt_length": len(prompt) if prompt else 0,
            "version": self.get_version(),
            "last_updated": self.get_last_updated(),
            "size": self.cache_file.stat().st_size if self.cache_file.exists() else 0,
        }


_prompt_cache = None


def get_prompt_cache(config_dir: str = "config") -> PromptSecure:
    global _prompt_cache
    if _prompt_cache is None:
        _prompt_cache = PromptSecure(config_dir=config_dir)
    return _prompt_cache
