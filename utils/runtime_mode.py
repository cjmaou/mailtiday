"""Compile-controlled release policy, independent of user environment overrides."""
import logging
import os


def is_compiled_release() -> bool:
    return "__compiled__" in globals()


def source_trace_enabled() -> bool:
    return not is_compiled_release() and os.getenv("GMAIL_AI_DEBUG_TRACE") == "1"


def enforce_release_logging() -> None:
    if is_compiled_release():
        logging.disable(max(logging.root.manager.disable, logging.DEBUG))


enforce_release_logging()
