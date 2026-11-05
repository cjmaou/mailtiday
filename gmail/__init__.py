from __future__ import annotations
# gmail/__init__.py
"""
Gmail package — all Gmail functionality in one place.

Layout
------
gmail/
  gmail_agent.py          — thin OAuth wrapper (GmailAPI)
  account_manager.py      — multi-account orchestrator (GmailAccountManager)
  agent.py                — UnifiedGmailAPI entry point
  graph.py                — sequential pipeline builder
  state.py                — GmailState TypedDict
  fetch.py                — fetch node
  classify.py             — classify node
  download.py             — download node
  generate.py             — generate/receipt node (Chain of Responsibility)
  process.py              — process node
  keep.py                 — keep node
  unimportant.py          — unimportant node
  collect.py              — result collector
  helpers.py              — shared utilities
  secure_loader.py        — encrypted prompt loader
  secure_pattern_cache.py
  structured_pattern_cache.py
  classification_chain.py

Moved from agents/
  agents/gmail_agent.py          → gmail/gmail_agent.py
  agents/gmail_account_manager.py → gmail/account_manager.py
  agents/gmail_unified_agent.py   → DELETED (was a stub re-export)
"""

from .gmail_orchestrator import UnifiedGmailAPI
from .state import GmailState, create_initial_state
from .graph import build_unified_gmail_graph
from .gmail_api import GmailAPI
from .account_manager import GmailAccountManager

__all__ = [
    "UnifiedGmailAPI",
    "GmailState",
    "create_initial_state",
    "build_unified_gmail_graph",
    "GmailAPI",
    "GmailAccountManager",
    "GmailAccountConfig",
    "build_account_configs",
]