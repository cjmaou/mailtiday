from __future__ import annotations
# gmail/mcp_gmail_client.py
"""
Client side of the Gmail MCP server: a synchronous facade with the same surface as GmailIMAPClient.

The agent code is synchronous (threads, LangGraph nodes), the MCP SDK is async. GmailMcpConnection bridges
the two: it runs ONE background event loop thread that owns the server subprocess and its session, and
lets any thread call tools with a plain blocking call.

Messages come back as ordinary email.message.EmailMessage objects (headers, text/html body, attachment
placeholders carrying filename + content type), with the same "id" header the IMAP client sets - so
get_header / get_email_body / has_attachment and the classify node work unchanged. Attachment BYTES are
fetched on demand with McpGmailClient.get_attachment().
"""

import asyncio
import atexit
import base64
import json
import logging
import os
import sys
import threading
import uuid
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from mcp import Client, StdioServerParameters
from utils.ai_trace import trace_event, traced_request
from utils.runtime_mode import application_executable, source_trace_enabled

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
_PASS_THROUGH_PREFIXES = ("GMAIL_", "KEYRING", "PYTHON_KEYRING", "PYTHONPATH", "VIRTUAL_ENV", "PYTHONUTF8")


class McpGmailError(RuntimeError):
    """A tool reported failure, or the server connection is gone."""


def default_server_params(extra_env: Optional[Dict[str, str]] = None) -> StdioServerParameters:
    """Launch the server with the same interpreter, from the project root so `gmail` / `utils` import.
    Only GMAIL_*/keyring-related variables are forwarded (plus the SDK's safe defaults like HOME, PATH)."""
    env = {k: v for k, v in os.environ.items() if k.startswith(_PASS_THROUGH_PREFIXES)}
    # The child has no terminal, so hand it the keyring password the parent already unlocked.
    # Only if the vault is already loaded: importing it here would pull keyring into the agent process.
    try:
        vault = sys.modules.get("utils.secrets_vault")
        pw = vault._vault_password if vault else None
        if pw:
            env[vault.KEYRING_PASSWORD_ENV] = pw
    except Exception as exc:
        logger.debug(f"Keyring password not forwarded to MCP server: {exc}")
    env.update(extra_env or {})
    return StdioServerParameters(
        command=application_executable(),
        args=["--mcp-server"] if os.getenv("GMAIL_AGENT_COMPILED") == "1" else ["-m", "mcp_servers.gmail_server"],
        cwd=os.getenv("GMAIL_AGENT_DATA_DIR", str(PROJECT_ROOT)) if os.getenv("GMAIL_AGENT_COMPILED") == "1" else str(PROJECT_ROOT),
        env=env or None,
    )


class GmailMcpConnection:
    """Owns one stdio server subprocess + the asyncio loop thread that talks to it."""

    def __init__(self, params: Optional[StdioServerParameters] = None, *,
                 startup_timeout: float = 180.0, call_timeout: float = 120.0):
        self._params = params or default_server_params()
        self._startup_timeout = startup_timeout   # generous: the server may be waiting for your vault password
        self._call_timeout = call_timeout
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._client: Optional[Client] = None
        self._stop: Optional[asyncio.Event] = None
        self._ready = threading.Event()
        self._finished = threading.Event()
        self._broken = False        # set when a transport-level failure shows the server is gone/hung
        self._error: Optional[BaseException] = None
        self._trace_id = uuid.uuid4().hex
        self._trace_calls = threading.local()

    # ---- lifecycle -------------------------------------------------------
    def start(self) -> "GmailMcpConnection":
        trace_event("MCP CONNECTION START", connection_id=self._trace_id)
        self._thread = threading.Thread(target=self._thread_main, name="gmail-mcp-loop", daemon=True)
        self._thread.start()
        if not self._ready.wait(self._startup_timeout):
            self.close()
            raise McpGmailError(f"Gmail MCP server did not become ready within {self._startup_timeout:.0f}s")
        if self._error is not None:
            raise McpGmailError(f"Gmail MCP server failed to start: {self._error!r}") from self._error
        return self

    def _thread_main(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._run())
        finally:
            self._loop.close()

    async def _run(self) -> None:
        self._stop = asyncio.Event()
        try:
            async with Client(self._params, read_timeout_seconds=self._call_timeout) as client:
                self._client = client
                trace_event("MCP INITIALIZED", connection_id=self._trace_id)
                if source_trace_enabled():
                    tools = await client.list_tools()
                    trace_event(
                        "MCP TOOL DISCOVERY", connection_id=self._trace_id,
                        tools=[tool.name for tool in tools.tools],
                    )
                self._ready.set()
                await self._stop.wait()
        except BaseException as exc:     # noqa: BLE001 - surfaced to start() or to the next call()
            self._error = exc
            logger.error("Gmail MCP connection ended: %r", exc)
        finally:
            self._client = None
            self._ready.set()
            self._finished.set()

    @property
    def alive(self) -> bool:
        return self._client is not None and not self._finished.is_set() and not self._broken

    def _mark_broken(self) -> None:
        """The server died or hung: report not-alive (so the factory restarts it) and unwind the session,
        which also reaps the subprocess."""
        self._broken = True
        if self._loop is not None and self._stop is not None:
            try:
                self._loop.call_soon_threadsafe(self._stop.set)
            except RuntimeError:
                pass

    def close(self) -> None:
        if self._loop is not None and self._stop is not None and not self._finished.is_set():
            try:
                self._loop.call_soon_threadsafe(self._stop.set)
            except RuntimeError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=15)

    # ---- calls -----------------------------------------------------------
    async def _acall(self, tool: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        client = self._client
        if client is None:
            raise McpGmailError("Gmail MCP connection is closed")
        result = await client.call_tool(tool, arguments)
        text = "".join(getattr(c, "text", "") or "" for c in result.content)
        if result.is_error:
            raise McpGmailError(f"{tool}: tool failed ({text or 'no detail'})")
        try:
            payload = json.loads(text)
        except ValueError as exc:
            raise McpGmailError(f"{tool}: server returned non-JSON output") from exc
        if not payload.get("ok"):
            detail = f" - {payload['detail']}" if payload.get("detail") else ""
            raise McpGmailError(f"{tool}: {payload.get('error', 'unknown_error')}{detail}")
        return payload

    def call(self, tool: str, **arguments: Any) -> Dict[str, Any]:
        with traced_request("mcp", tool) as request:
            self._trace_calls.request = request
            trace_event("MCP TOOL INVOCATION", tool=tool, connection_id=self._trace_id)
            payload = self._call(tool, **arguments)
            trace_event(
                "MCP TOOL RETURNED", tool=tool, connection_id=self._trace_id,
                result_fields=sorted(payload),
            )
            return payload

    def trace_consumed(self, consumer: str, **counts: Any) -> None:
        if not source_trace_enabled():
            return
        request = self._trace_calls.request
        trace_event(
            "MCP RESULT CONSUMED", request_id=request.request_id,
            backend=request.backend, model=request.model, consumer=consumer,
            connection_id=self._trace_id, **counts,
        )

    def _call(self, tool: str, **arguments: Any) -> Dict[str, Any]:
        if not self.alive or self._loop is None:
            raise McpGmailError("Gmail MCP connection is not running")
        future = asyncio.run_coroutine_threadsafe(self._acall(tool, arguments), self._loop)
        try:
            return future.result(timeout=self._call_timeout + 5)
        except McpGmailError:
            raise
        except Exception as exc:         # transport died, timeout, protocol error ...
            self._mark_broken()
            raise McpGmailError(f"{tool}: {type(exc).__name__}: {exc}") from exc


def message_from_payload(payload: Dict[str, Any], account: str) -> EmailMessage:
    """Rebuild a standard email message from the server's JSON."""
    msg = EmailMessage()
    for name, value in (payload.get("headers") or {}).items():
        msg[name] = " ".join(str(value).split())
    msg["id"] = str(payload["id"])                         # the header GmailIMAPClient messages carry
    msg["X-Gmail-Account"] = account
    text, html = payload.get("text") or "", payload.get("html") or ""
    if text and html:
        msg.set_content(text)
        msg.add_alternative(html, subtype="html")
    elif html:
        msg.set_content(html, subtype="html")
    else:
        msg.set_content(text)
    for att in payload.get("attachments") or []:
        maintype, _, subtype = (att.get("content_type") or "application/octet-stream").partition("/")
        msg.add_attachment(b"", maintype=maintype, subtype=subtype or "octet-stream",
                           filename=att.get("filename") or f"attachment-{att.get('index', 0)}")
    msg.mcp_attachments = list(payload.get("attachments") or [])   # metadata incl. size, for download code
    return msg


class McpGmailClient:
    """One Gmail account, reached through the shared MCP connection. Drop-in for GmailIMAPClient."""

    def __init__(self, connection: GmailMcpConnection, email: str, fetch_limit: Optional[int] = None,
                 *, account_email: Optional[str] = None):
        self._conn = connection
        self.account_key = email
        self.email = account_email if account_email is not None else email
        if not isinstance(self.email, str) or not self.email:
            raise ValueError("MCP mailbox address must be nonempty text.")
        self._fetch_limit = fetch_limit or int(os.getenv("GMAIL_MCP_FETCH_LIMIT", "200"))
        self._callback: Optional[Callable[[Dict[str, Any]], None]] = None

    def ensure_connected(self) -> bool:
        try:
            connected = bool(self._conn.call("ping", account=self.account_key).get("connected"))
            self._conn.trace_consumed("McpGmailClient.ensure_connected", connected=connected)
            return connected
        except McpGmailError as exc:
            logger.error("ping failed for %s: %s", self.email, exc)
            return False

    def fetch_all_unread(self) -> List[EmailMessage]:
        payload = self._conn.call("fetch_unread", account=self.account_key, max_results=self._fetch_limit)
        if payload.get("total_unread", 0) > payload.get("count", 0):
            logger.debug("%s: %d unread, returning the newest %d", self.email, payload["total_unread"], payload["count"])
        messages = [message_from_payload(m, self.account_key) for m in payload["messages"]]
        self._conn.trace_consumed("McpGmailClient.fetch_all_unread -> gmail.fetch", messages=len(messages))
        return messages

    def mark_as_read(self, msg_id: str) -> bool:
        done = bool(self._conn.call("mark_as_read", account=self.account_key, message_id=str(msg_id)).get("done"))
        self._conn.trace_consumed("McpGmailClient.mark_as_read", done=done)
        return done

    def mark_as_unread(self, msg_id: str) -> bool:
        done = bool(self._conn.call("mark_as_unread", account=self.account_key, message_id=str(msg_id)).get("done"))
        self._conn.trace_consumed("McpGmailClient.mark_as_unread", done=done)
        return done

    def get_attachment(self, msg_id: str, index: int) -> Dict[str, Any]:
        """{"filename", "content_type", "size", "data": bytes} for one attachment of a recently fetched message."""
        p = self._conn.call("get_attachment", account=self.account_key, message_id=str(msg_id), index=int(index))
        attachment = {"filename": p["filename"], "content_type": p["content_type"], "size": p["size"],
                      "data": base64.b64decode(p["data_b64"])}
        self._conn.trace_consumed("McpGmailClient.get_attachment -> gmail.download", size=p["size"])
        return attachment

    def set_message_callback(self, callback: Optional[Callable[[Dict[str, Any]], None]]) -> None:
        self._callback = callback

    def idle_once(self, window_seconds: float = 10.0) -> int:
        """Long-poll the server for new mail; fires the callback if anything arrived."""
        try:
            n = int(self._conn.call("wait_for_new_mail", account=self.account_key, timeout_seconds=window_seconds)
                    .get("new_mail", 0))
            self._conn.trace_consumed("McpGmailClient.idle_once", arrivals=n)
        except McpGmailError as exc:
            logger.warning("wait_for_new_mail failed for %s: %s", self.email, exc)
            return 0
        if n and self._callback:
            try:
                self._callback({"account": self.account_key, "count": n, "source": "mcp"})
            except Exception:
                logger.exception("new-mail callback raised")
        return n

    def stop(self) -> None:
        """Per-account stop is a no-op: the connection is shared. Use client_factory.reset_gmail_clients()."""

    def __getattr__(self, name: str) -> Any:
        # AttributeError (not NotImplementedError) so hasattr() probes elsewhere keep working
        raise AttributeError(
            f"{type(self).__name__} has no {name!r}: that IMAP-client method is not exposed by the Gmail MCP "
            f"server yet. Add a tool in mcp_servers/gmail_server.py and a method here."
        )


def close_on_exit(connection: GmailMcpConnection) -> None:
    atexit.register(connection.close)
