# utils/env_loader.py
"""
Central environment loader.
All project modules MUST use load_project_env() from this module
instead of calling load_dotenv() directly.

Config file: config.env (project root)
"""
from __future__ import annotations

import os
import threading
from pathlib import Path
from utils.runtime_paths import resolve_data_dir

_lock = threading.Lock()
_loaded = False

# ── Resolve project root (this file lives at <root>/utils/env_loader.py) ──
_PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
ENV_FILE_NAME: str = "config.env"
ENV_FILE_PATH: Path = Path(os.environ["GMAIL_AGENT_CONFIG_FILE"]).expanduser() if os.getenv("GMAIL_AGENT_CONFIG_FILE") else _PROJECT_ROOT / ENV_FILE_NAME


def load_project_env(*, force: bool = False) -> Path | None:
    """
    Load config.env from the project root exactly once (thread-safe).

    Args:
        force: Re-load even if already loaded (useful in tests).

    Returns:
        Path to the loaded env file, or None if not found.
    """
    global _loaded, ENV_FILE_PATH

    with _lock:
        if force:
            ENV_FILE_PATH = (
                Path(os.environ["GMAIL_AGENT_CONFIG_FILE"]).expanduser().resolve()
                if os.getenv("GMAIL_AGENT_CONFIG_FILE") else _PROJECT_ROOT / ENV_FILE_NAME
            )
        if _loaded and not force:
            return ENV_FILE_PATH if ENV_FILE_PATH.exists() else None

        try:
            from dotenv import load_dotenv  # soft dependency
        except ImportError as exc:
            import warnings
            warnings.warn(
                "python-dotenv is not installed; config.env will not be loaded. "
                f"Install it with: pip install python-dotenv  ({exc})",
                RuntimeWarning,
                stacklevel=2,
            )
            return None

        if ENV_FILE_PATH.exists():
            load_dotenv(ENV_FILE_PATH, override=False)
            if os.getenv("GMAIL_AGENT_DATA_DIR") or os.getenv("AGENT_DATA_DIR"):
                os.environ["GMAIL_AGENT_DATA_DIR"] = str(resolve_data_dir())
            _loaded = True
            return ENV_FILE_PATH
        else:
            import warnings
            warnings.warn(
                f"config.env not found at {ENV_FILE_PATH}. "
                "Copy config_env_template.txt to config.env and fill in your values.",
                RuntimeWarning,
                stacklevel=2,
            )
            _loaded = True  # don't retry on every import
            return None


# ── Auto-load on import (mirrors previous load_dotenv() at module level) ──
load_project_env()