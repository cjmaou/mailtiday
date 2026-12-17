from __future__ import annotations

import os
from pathlib import Path


def resolve_env_file(directory: Path) -> Path:
    """Prefer .env, retaining existing config.env installations as a fallback."""
    override = os.getenv("GMAIL_AGENT_CONFIG_FILE")
    if override:
        return Path(override).expanduser().resolve()
    path = directory / ".env"
    legacy = directory / "config.env"
    return legacy if not path.exists() and legacy.exists() else path


def resolve_data_dir(default: Path | None = None) -> Path:
    """Resolve relative data directories against the user's home, never cwd."""
    value = os.getenv("GMAIL_AGENT_DATA_DIR") or os.getenv("AGENT_DATA_DIR")
    path = Path(value).expanduser() if value else default or Path.home() / ".gmail_agent"
    if not path.is_absolute():
        path = Path.home() / path
    return path.resolve()


def resolve_model_path(base_dir: Path) -> Path:
    value = os.getenv("LLAMA_MODEL_PATH", "").strip()
    path = Path(value).expanduser() if value else Path("llm/qwen2.5-1.5b-instruct-q4_k_m.gguf")
    if not path.is_absolute():
        path = base_dir / path
    return path.resolve()


def resolve_memory_path() -> Path:
    return resolve_data_dir() / "learning" / "memory.db"
