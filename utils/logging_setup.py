"""End-user logging: INFO to a small rotating file, DEBUG off, addresses and amounts redacted."""
from __future__ import annotations

import logging
import os
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

_EMAIL = re.compile(r"[\w.+'-]+@([\w-]+(?:\.[\w-]+)+)")
_MONEY = re.compile(r"\$\s?\d[\d,]*(?:\.\d+)?")


class RedactingFormatter(logging.Formatter):
    """Redacts the final text, so traceback messages are covered too."""

    def format(self, record: logging.LogRecord) -> str:
        text = _EMAIL.sub(r"***@\1", super().format(record))
        return _MONEY.sub("$***", text)


def setup_logging(log_location: Path) -> Path:
    """Add a rotating file handler without replacing existing console handlers.

    `log_location` may be the configured log file or a directory. Directory
    compatibility resolves to `gmail_agent.log`.
    """
    log_location = Path(log_location)
    if log_location.suffix:
        path = log_location
    else:
        path = log_location / "gmail_agent.log"
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)

    root = logging.getLogger()
    existing = next(
        (handler for handler in root.handlers
         if isinstance(handler, RotatingFileHandler)
         and getattr(handler, "baseFilename", "") == os.path.abspath(str(path))),
        None,
    )
    if existing is None:
        handler = RotatingFileHandler(path, maxBytes=5_000_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        os.chmod(path, 0o600)
        root.addHandler(handler)

    # Preserve the level selected by main.py (INFO normally, DEBUG only explicitly
    # in source mode, WARNING in compiled release). Do not clear console handlers.
    for noisy in ("httpx", "httpcore", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return path
