"""MCP vs in-process parity through GmailClientPort, feeding the pipeline's fetch step.

The MCP side needs the `mcp` package (Python 3.10+); it is skipped otherwise. The in-process side is a
fake port client built from the same in-memory mailbox, so no network or real mailbox is involved.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from gmail.fetch import create_fetch_node
from gmail.graph import GmailPipeline
from gmail.ports import GmailClientPort
from gmail.state import create_initial_state

mcp = pytest.importorskip("mcp", reason="MCP mode needs Python 3.10+")

from mcp_servers.gmail_server import FakeBackend  # noqa: E402
from gmail.mcp_gmail_client import McpGmailClient  # noqa: E402
from tests.test_mcp_gmail import A, fake_server, sample_data  # noqa: E402


class InProcessFake:
    """Stands in for GmailIMAPClient: same port surface, same message objects, no IMAP."""

    def __init__(self, email, backend):
        self.email, self._backend, self.read = email, backend, []

    def ensure_connected(self):
        return True

    def fetch_all_unread(self):
        msgs = self._backend.fetch_unread(self.email)
        for m in msgs:
            m["X-Gmail-Account"] = self.email
        return list(msgs)

    def mark_as_read(self, msg_id):
        self.read.append(msg_id)
        return self._backend.mark_read(self.email, msg_id)

    def mark_as_unread(self, msg_id):
        return True

    def set_message_callback(self, callback):
        self.callback = callback

    def idle_once(self, window_seconds=10.0):
        return 0

    def stop(self):
        pass


@pytest.fixture(autouse=True)
def _no_tracker_skip(monkeypatch):
    monkeypatch.delenv("GMAIL_MAX_FETCH", raising=False)
    monkeypatch.setattr(
        "gmail.processed_tracker.get_processed_tracker",
        lambda: SimpleNamespace(
            should_process=lambda *args, **kwargs: True,
            claim=lambda *args, **kwargs: True,
        ),
    )


def run_fetch(client, max_results=50):
    pipe = GmailPipeline([("fetch", create_fetch_node(client))])
    return pipe.invoke(create_initial_state(max_results))


def summarize(state):
    return [(m["id"], str(m["Subject"]), str(m["From"])) for m in state["raw_messages"]]


def test_both_adapters_satisfy_the_port():
    with fake_server() as conn:
        assert isinstance(McpGmailClient(conn, A), GmailClientPort)
    assert isinstance(InProcessFake(A, FakeBackend(sample_data())), GmailClientPort)


def test_fetch_step_gives_the_same_messages_over_both_transports():
    inproc = run_fetch(InProcessFake(A, FakeBackend(sample_data())))
    with fake_server() as conn:
        mcp_state = run_fetch(McpGmailClient(conn, A))
    assert [m[0] for m in summarize(inproc)] == ["103", "102", "101"]
    assert summarize(inproc) == summarize(mcp_state)
    assert inproc["total_emails"] == mcp_state["total_emails"] == 3


def test_max_results_cap_applies_identically():
    inproc = run_fetch(InProcessFake(A, FakeBackend(sample_data())), max_results=2)
    with fake_server() as conn:
        mcp_state = run_fetch(McpGmailClient(conn, A), max_results=2)
    assert [m[0] for m in summarize(inproc)] == [m[0] for m in summarize(mcp_state)] == ["103", "102"]


def test_mark_as_read_round_trips_on_both_transports():
    fake = InProcessFake(A, FakeBackend(sample_data()))
    fake.mark_as_read("103")
    assert "103" not in [m["id"] for m in fake.fetch_all_unread()]
    with fake_server() as conn:
        client = McpGmailClient(conn, A)
        client.mark_as_read("103")
        assert "103" not in [m["id"] for m in client.fetch_all_unread()]
