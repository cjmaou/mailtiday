"""Compile-controlled release policy, independent of user environment overrides."""
import logging
import os
import sys

_compiled = globals().get("__compiled__")
_onefile_executable = os.path.abspath(sys.argv[0]) if _compiled and _compiled.onefile else None


def is_compiled_release() -> bool:
    return "__compiled__" in globals()


def application_executable() -> str:
    return _onefile_executable or sys.executable


def source_trace_enabled() -> bool:
    return not is_compiled_release() and os.getenv("GMAIL_AI_DEBUG_TRACE") == "1"


def enforce_release_logging() -> None:
    if is_compiled_release():
        logging.disable(max(logging.root.manager.disable, logging.DEBUG))


enforce_release_logging()
