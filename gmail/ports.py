from __future__ import annotations
# gmail/ports.py
"""
The surface the agent needs from "a Gmail account", independent of HOW it is reached.

The in-process Gmail and provider IMAP clients implement this surface. Account management and
pipeline nodes depend on these mailbox operations rather than a concrete provider implementation.
"""

import re
from typing import Any, Callable, Dict, List, Optional, Protocol, runtime_checkable


def mailbox_key(client: Any) -> str:
    key = getattr(client, "account_key", None)
    if not isinstance(key, str):
        key = getattr(client, "email", None)
    if not isinstance(key, str) or not key:
        raise ValueError("Mailbox client has no account identity.")
    return key


def message_uid(message_id: Any) -> int:
    value = str(message_id)
    if re.fullmatch(r"[0-9]+", value):
        return int(value)
    if re.fullmatch(r"[0-9]+\.[0-9]+", value):
        return int(value.split(".", 1)[1])
    return 0


@runtime_checkable
class GmailClientPort(Protocol):
    email: str

    def ensure_connected(self) -> bool: ...
    def fetch_all_unread(self) -> List[Any]: ...
    def mark_as_read(self, msg_id: str) -> Any: ...
    def mark_as_unread(self, msg_id: str) -> Any: ...
    def set_message_callback(self, callback: Optional[Callable[[Dict[str, Any]], None]]) -> None: ...
    def idle_once(self, window_seconds: float = 10.0) -> Any: ...
    def stop(self) -> None: ...
