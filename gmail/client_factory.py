from __future__ import annotations
# gmail/client_factory.py
"""
One switch for how the agent reaches Gmail:

    GMAIL_AGENT_TRANSPORT=inprocess   (default) - today's in-process IMAP clients
    GMAIL_AGENT_TRANSPORT=mcp                   - the same calls through the Gmail MCP server (stdio subprocess)

GmailAccountManager calls get_gmail_clients() / reset_gmail_clients() instead of the IMAP functions directly.
"""

import logging
import os
import threading
from typing import Any, List, Optional

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_connection: Optional[Any] = None       # GmailMcpConnection


def transport() -> str:
    return os.getenv("GMAIL_AGENT_TRANSPORT", "inprocess").strip().lower()


def get_gmail_clients(force_reconnect: bool = False) -> List[Any]:
    if transport() != "mcp":
        from .imap_client import get_imap_clients
        return get_imap_clients(force_reconnect=force_reconnect)

    from .mcp_gmail_client import GmailMcpConnection, McpGmailClient, close_on_exit
    global _connection
    with _lock:
        # force_reconnect only restarts a DEAD server: restarting a live one would re-ask for the vault password.
        if _connection is None or not _connection.alive:
            if _connection is not None:
                _connection.close()
            logger.debug("Starting Gmail MCP server (stdio)...")
            _connection = GmailMcpConnection().start()
            close_on_exit(_connection)
        conn = _connection
    response = conn.call("list_accounts")
    accounts = response["accounts"]
    emails = response.get("account_emails", {})
    if not isinstance(emails, dict):
        raise ValueError("MCP server returned invalid account addresses.")
    conn.trace_consumed("client_factory.get_gmail_clients", accounts=len(accounts))
    return [McpGmailClient(conn, account, account_email=emails.get(account, account)) for account in accounts]


def reset_gmail_clients() -> None:
    if transport() != "mcp":
        from .imap_client import reset_imap_clients
        reset_imap_clients()
        return
    global _connection
    with _lock:
        if _connection is not None:
            _connection.close()
            _connection = None
