from __future__ import annotations
# ai_agent/agents/gmail/state.py
"""State definitions for Gmail processing graph."""
from typing import Any, Dict, List, TypedDict


class GmailState(TypedDict):
    max_results: int | None
    reprocess_since: float | None
    raw_messages: List[Dict]
    classified: List[Dict]
    receipt_paths: List[str]
    generated_receipts: List[Dict]
    expenses_result: Dict[str, Any]
    marked_read_count: int
    kept_unread_count: int
    errors: List[str]
    # Keys returned by the "collect" step (collect_results in collect.py).
    status: str
    scanned: int
    saved: int
    total: float
    processed_emails: List[Dict]


def create_initial_state(max_results: int | None = 50, *, reprocess_since: float | None = None) -> GmailState:
    """Create initial state for Gmail processing."""
    return {
        "max_results": max_results,
        "reprocess_since": reprocess_since,
        "raw_messages": [],
        "classified": [],
        "receipt_paths": [],
        "generated_receipts": [],
        "expenses_result": {},
        "marked_read_count": 0,
        "kept_unread_count": 0,
        "errors": [],
        "status": "",
        "scanned": 0,
        "saved": 0,
        "total": 0.0,
        "processed_emails": [],
    }