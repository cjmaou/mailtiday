"""End-user logging: INFO to a small rotating file, DEBUG off, addresses and amounts redacted."""
from __future__ import annotations

import logging
import os
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

_EMAIL = re.compile(r"[\w.+'-]+@([\w-]+(?:\.[\w-]+)+)")
_MONEY = re.compile(r"\$\s?\d[\d,]*(?:\.\d+)?")
_SENSITIVE_QUERY = re.compile(
    r"(?i)([?&](?:email|e-mail|user(?:name)?|login|token|access_token|refresh_token|code|password)=)"
    r"(?:3d|%3d)?[^&#\s\"'<>]*"
)


class RedactingFormatter(logging.Formatter):
    """Redacts the final text, so traceback messages are covered too."""

    def format(self, record: logging.LogRecord) -> str:
        text = _EMAIL.sub(r"***@\1", super().format(record))
        text = _SENSITIVE_QUERY.sub(r"\1[REDACTED]", text)
        return _MONEY.sub("$***", text)


class OperationalFormatter(RedactingFormatter):
    """Concise operational messages; include logger names for DEBUG diagnostics."""

    def __init__(self):
        super().__init__("%(asctime)s | %(levelname)-8s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
        self._debug_formatter = RedactingFormatter(
            "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
        )

    def format(self, record: logging.LogRecord) -> str:
        if record.levelno == logging.DEBUG:
            return self._debug_formatter.format(record)
        return super().format(record)


class OperationalLogFilter(logging.Filter):
    """At normal verbosity, allow INFO only for final per-email summaries."""

    def filter(self, record: logging.LogRecord) -> bool:
        root_level = logging.getLogger().getEffectiveLevel()
        if record.levelno < root_level:
            return False
        return not (root_level >= logging.INFO and record.levelno == logging.INFO
                    and record.name != "mailtiday.email")


def configure_operational_handler(handler: logging.Handler) -> None:
    handler.setFormatter(OperationalFormatter())
    if not any(isinstance(f, OperationalLogFilter) for f in handler.filters):
        handler.addFilter(OperationalLogFilter())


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
        configure_operational_handler(handler)
        os.chmod(path, 0o600)
        root.addHandler(handler)
    else:
        configure_operational_handler(existing)

    # Preserve the level selected by main.py (INFO normally, DEBUG only explicitly
    # in source mode, INFO in compiled release). Do not clear console handlers.
    # Protocol-level IMAP and third-party TTS diagnostics are noisy and can
    # expose account or message text even when application logging is DEBUG.
    for noisy in ("httpx", "httpcore", "urllib3", "imapclient", "imaplib", "gtts"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return path
