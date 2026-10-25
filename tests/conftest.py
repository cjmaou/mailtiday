from __future__ import annotations
"""Test bootstrap: isolate HOME (gmail.* writes caches under ~/.gmail_agent at import
time), put the project root on sys.path and stub langgraph if it isn't installed."""
import os
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ["HOME"] = tempfile.mkdtemp(prefix="gmail_test_home_")
for var in ("GMAIL_READ_MIN_CONFIDENCE", "GMAIL_AGENT_PROTECTED_DOMAINS",
            "GMAIL_AGENT_PROTECTED_KEYWORDS", "GMAIL_AGENT_ALLOW_UNVERIFIED_READ"):
    os.environ.pop(var, None)

try:  # pragma: no cover
    import langgraph.graph  # noqa: F401
except Exception:
    pkg, mod = types.ModuleType("langgraph"), types.ModuleType("langgraph.graph")
    mod.END, mod.StateGraph = "END", object
    sys.modules["langgraph"], sys.modules["langgraph.graph"] = pkg, mod
