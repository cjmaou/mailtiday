"""
Tests for the Gmail MCP server + client.

Run from the project root, inside the virtualenv that has `mcp` installed:
    python3 tests/test_mcp_gmail.py
    python3 -m pytest tests/test_mcp_gmail.py -v

The server is started as a REAL subprocess over stdio with an in-memory mailbox behind it (--backend fake),
so these tests exercise the actual protocol, the sync/async bridge and process lifecycle - not mocks.
"""
import asyncio
import base64
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mcp import Client, StdioServerParameters  # noqa: E402

from gmail.mcp_gmail_client import (  # noqa: E402
    GmailMcpConnection, McpGmailClient, McpGmailError, message_from_payload,
)
from gmail.ports import GmailClientPort  # noqa: E402
from mcp_servers.gmail_server import FakeBackend, build_server  # noqa: E402

A, B = "a@example.test", "b@example.test"
PDF = b"%PDF-1.4 fake statement bytes"


def sample_data(**extra):
    # deliberately NOT in date order, so we can prove the server sorts newest-first
    data = {"accounts": {
        A: {"idle_arrivals": 2, "messages": [
            {"id": "101", "from": "NorthBank <statements@northbank.example>", "subject": "Your October statement is ready",
             "date": "Mon, 26 Oct 2026 09:00:00 -0600", "body": "Statement balance: $1,204.55",
             "attachments": [{"filename": "statement.pdf", "content_type": "application/pdf",
                              "data_b64": base64.b64encode(PDF).decode()}]},
            {"id": "103", "from": "Gov of Alberta <noreply@health.alberta.ca>", "subject": "You have been assigned a new activity",
             "date": "Sun, 01 Nov 2026 08:15:00 +0000", "body": "Sign in to view the activity."},
            {"id": "102", "from": "=?utf-8?q?Caf=C3=A9_Bank?= <info@cafe.example>", "subject": "=?utf-8?q?Caf=C3=A9_re=C3=A7u?=",
             "date": "Fri, 30 Oct 2026 12:00:00 +0000", "body": "plain text body", "html": "<p>html <b>body</b></p>",
             "attachments": [{"filename": "big.bin", "content_type": "application/octet-stream",
                              "data_b64": base64.b64encode(b"x" * 2000).decode()}]},
        ]},
        B: {"messages": [{"id": "7", "from": "Shop <no-reply@shop.example>", "subject": "Your order has shipped",
                          "date": "Thu, 29 Oct 2026 10:00:00 +0000", "body": "tracking"}]},
    }}
    data.update(extra)
    return data


@contextlib.contextmanager
def fake_server(data=None, env=None, call_timeout=30.0):
    tmp = tempfile.mkdtemp(prefix="gmail_mcp_test_")
    path = Path(tmp) / "fake.json"
    path.write_text(json.dumps(data or sample_data()))
    full_env = {"GMAIL_MCP_FAKE_DATA": str(path), "GMAIL_MCP_BACKEND": "fake", **(env or {})}
    params = StdioServerParameters(command=sys.executable, args=["-m", "mcp_servers.gmail_server", "--backend", "fake"],
                                   cwd=str(ROOT), env=full_env)
    conn = GmailMcpConnection(params, startup_timeout=60, call_timeout=call_timeout).start()
    try:
        yield conn
    finally:
        conn.close()
        shutil.rmtree(tmp, ignore_errors=True)


class Skip(Exception):
    pass


# ══════════════ tool surface & least privilege (in-process, no subprocess) ══════════════

def test_tool_surface_is_exactly_the_narrow_list():
    """No delete / send / move / label / free-form search: that is the whole point of the boundary."""
    async def run():
        async with Client(build_server(FakeBackend(sample_data()))) as c:
            return {t.name: t for t in (await c.list_tools()).tools}
    tools = asyncio.run(run())
    assert set(tools) == {"list_accounts", "ping", "fetch_unread", "mark_as_read", "mark_as_unread",
                          "get_attachment", "wait_for_new_mail"}, sorted(tools)
    assert all(not (t.annotations and t.annotations.destructive_hint) for t in tools.values())
    assert tools["fetch_unread"].annotations.read_only_hint is True
    assert tools["mark_as_read"].annotations.idempotent_hint is True


def test_bad_inputs_are_rejected_with_codes_not_crashes():
    async def run():
        async with Client(build_server(FakeBackend(sample_data()))) as c:
            out = {}
            for label, tool, args in [("acct", "fetch_unread", {"account": "nobody@x"}),
                                      ("id", "mark_as_read", {"account": A, "message_id": "1; DROP"}),
                                      ("idx", "get_attachment", {"account": A, "message_id": "101", "index": 0})]:
                r = await c.call_tool(tool, {**args})
                out[label] = json.loads(r.content[0].text)
            return out
    out = asyncio.run(run())
    assert out["acct"]["error"] == "unknown_account"
    assert out["id"]["error"] == "invalid_message_id"
    assert out["idx"]["error"] == "message_not_cached"          # never fetched in this session


# ══════════════ end to end over stdio ══════════════

def test_accounts_and_ping():
    with fake_server() as conn:
        assert conn.call("list_accounts")["accounts"] == [A, B]
        assert McpGmailClient(conn, A).ensure_connected() is True


def test_qualified_account_routes_over_mcp_separately_from_display_address():
    data = sample_data()
    key = f"imap:{A}"
    data["accounts"][key] = {
        "messages": [{"id": "101", "from": "other@example.test", "subject": "Other mailbox", "body": "hello"}],
    }
    with fake_server(data) as conn:
        client = McpGmailClient(conn, key, account_email=A)
        assert client.email == A
        assert client.ensure_connected()
        assert [str(msg["Subject"]) for msg in client.fetch_all_unread()] == ["Other mailbox"]
        assert client.mark_as_read("101")
        assert client.fetch_all_unread() == []
        assert len(McpGmailClient(conn, A).fetch_all_unread()) == 3


def test_fetch_is_newest_first_and_messages_look_like_the_imap_client_ones():
    with fake_server() as conn:
        msgs = McpGmailClient(conn, A).fetch_all_unread()
    assert [m["id"] for m in msgs] == ["103", "102", "101"], [m["id"] for m in msgs]   # Nov 1, Oct 30, Oct 26
    m = {x["id"]: x for x in msgs}
    assert str(m["103"]["From"]) == "Gov of Alberta <noreply@health.alberta.ca>"
    assert str(m["102"]["Subject"]) == "Café reçu" and "Café Bank" in str(m["102"]["From"])   # RFC 2047 decoded server-side
    assert m["101"].get("id") == "101" and m["101"]["X-Gmail-Account"] == A
    assert "Statement balance: $1,204.55" in m["101"].get_body(preferencelist=("plain",)).get_content()
    assert "html" in m["102"].get_body(preferencelist=("html",)).get_content()
    names = [p.get_filename() for p in m["101"].walk() if p.get_filename()]
    assert names == ["statement.pdf"], names                    # has_attachment()-style checks keep working
    assert [a["size"] for a in m["101"].mcp_attachments] == [len(PDF)]


def test_fetch_limit_keeps_the_newest():
    with fake_server() as conn:
        msgs = McpGmailClient(conn, A, fetch_limit=2).fetch_all_unread()
    assert [m["id"] for m in msgs] == ["103", "102"]


def test_mark_read_and_unread_round_trip():
    with fake_server() as conn:
        c = McpGmailClient(conn, A)
        assert c.mark_as_read("103") is True
        assert "103" not in [m["id"] for m in c.fetch_all_unread()]
        assert c.mark_as_read("103") is True                    # idempotent
        assert c.mark_as_unread("103") is True
        assert "103" in [m["id"] for m in c.fetch_all_unread()]
        assert c.mark_as_read("does-not-exist") is False


def test_attachment_bytes_and_error_paths():
    with fake_server(env={"GMAIL_MCP_MAX_ATTACHMENT_BYTES": "1000"}) as conn:
        c = McpGmailClient(conn, A)
        try:
            c.get_attachment("101", 0)
            raise AssertionError("expected message_not_cached before any fetch")
        except McpGmailError as e:
            assert "message_not_cached" in str(e)
        c.fetch_all_unread()
        att = c.get_attachment("101", 0)
        assert att["data"] == PDF and att["filename"] == "statement.pdf" and att["content_type"] == "application/pdf"
        for args, code in [(("101", 5), "attachment_not_found"), (("102", 0), "attachment_too_large")]:
            try:
                c.get_attachment(*args)
                raise AssertionError(f"expected {code}")
            except McpGmailError as e:
                assert code in str(e), str(e)


def test_unknown_account_surfaces_as_a_clear_error():
    with fake_server() as conn:
        try:
            McpGmailClient(conn, "nobody@x").fetch_all_unread()
            raise AssertionError("expected an error")
        except McpGmailError as e:
            assert "unknown_account" in str(e)
        assert McpGmailClient(conn, "nobody@x").ensure_connected() is False   # ensure_connected never raises


def test_idle_long_poll_fires_the_callback_once():
    with fake_server() as conn:
        c, seen = McpGmailClient(conn, A), []
        c.set_message_callback(seen.append)
        assert c.idle_once(window_seconds=1.0) == 2
        assert seen == [{"account": A, "count": 2, "source": "mcp"}]
        assert c.idle_once(window_seconds=1.0) == 0 and len(seen) == 1


def test_server_crash_is_reported_quickly_not_hung():
    with fake_server(data=sample_data(crash_on_fetch=True), call_timeout=20) as conn:
        c = McpGmailClient(conn, A)
        t = time.time()
        try:
            c.fetch_all_unread()
            raise AssertionError("expected McpGmailError after the server died")
        except McpGmailError:
            pass
        assert time.time() - t < 15, "a dead server must fail fast"
        time.sleep(0.5)
        assert conn.alive is False
        try:
            c.ensure_connected() and (_ for _ in ()).throw(AssertionError("must not report connected"))
        except McpGmailError:
            pass


def test_client_conforms_to_the_port_and_unknown_methods_do_not_break_hasattr():
    with fake_server() as conn:
        c = McpGmailClient(conn, A)
        assert isinstance(c, GmailClientPort)
        assert hasattr(c, "fetch_unread") is False               # AttributeError, so fetch.py-style probes keep working
        try:
            c.some_imap_only_method()
        except AttributeError as e:
            assert "not exposed by the Gmail MCP server" in str(e)


def test_projects_fetch_node_works_unchanged_with_mcp_messages():
    """The real gmail/fetch.py: sorts newest-first, applies its own cap, reads msg.get('id')."""
    try:
        from gmail.fetch import create_fetch_node
    except Exception as exc:
        raise Skip(f"gmail.fetch not importable here: {exc}")
    home = tempfile.mkdtemp()
    old = os.environ.get("HOME"), os.environ.get("USERPROFILE")
    os.environ["HOME"] = os.environ["USERPROFILE"] = home
    try:
        with fake_server() as conn:
            node = create_fetch_node(McpGmailClient(conn, A))
            out = node({"max_results": 2})
    finally:
        for k, v in zip(("HOME", "USERPROFILE"), old):
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        shutil.rmtree(home, ignore_errors=True)
    assert [m["id"] for m in out["raw_messages"]] == ["103", "102"] and out["total_emails"] == 2, out


def test_factory_switches_transport_and_the_agent_process_never_loads_keyring_or_imap():
    tmp = tempfile.mkdtemp()
    path = Path(tmp) / "fake.json"
    path.write_text(json.dumps(sample_data()))
    code = (
        "import sys, json\n"
        "from gmail.client_factory import get_gmail_clients, reset_gmail_clients, transport\n"
        "clients = get_gmail_clients()\n"
        "ids = [m['id'] for m in clients[0].fetch_all_unread()]\n"
        "reset_gmail_clients()\n"
        "print(json.dumps({'transport': transport(), 'accounts': [c.email for c in clients], 'ids': ids,\n"
        "                  'keyring_loaded': 'keyring' in sys.modules, 'imap_loaded': 'gmail.imap_client' in sys.modules}))\n"
    )
    env = dict(os.environ, GMAIL_AGENT_TRANSPORT="mcp", GMAIL_MCP_BACKEND="fake", GMAIL_MCP_FAKE_DATA=str(path),
               PYTHONPATH=str(ROOT))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=str(ROOT), timeout=90)
    shutil.rmtree(tmp, ignore_errors=True)
    assert r.returncode == 0, r.stderr[-800:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["transport"] == "mcp" and out["accounts"] == [A, B] and out["ids"] == ["103", "102", "101"], out
    assert out["keyring_loaded"] is False and out["imap_loaded"] is False, out


def test_message_payload_with_hostile_header_values_cannot_inject_headers():
    msg = message_from_payload({"id": "9", "headers": {"Subject": "hello\r\nBcc: evil@x", "From": "a@b.c"},
                                "text": "t", "html": "", "attachments": []}, A)
    assert "evil@x" not in [str(v) for k, v in msg.items() if k.lower() == "bcc"] and msg.get("Bcc") is None
    assert "\n" not in str(msg["Subject"])


def test_source_trace_proves_real_tool_invocation_and_result_consumption():
    import io
    from unittest.mock import patch

    print("TEST: Source tracing of real stdio MCP fetch and read-flag operations.")
    print("EXPECTED: Initialization, discovery, invocation and consuming steps are distinct and correlated.")
    stream = io.StringIO()
    with patch.dict(os.environ, {"GMAIL_AI_DEBUG_TRACE": "1"}), contextlib.redirect_stderr(stream):
        with fake_server() as connection:
            client = McpGmailClient(connection, A)
            assert len(client.fetch_all_unread()) == 3
            assert client.mark_as_read("101")
            assert len(client.fetch_all_unread()) == 2
    records = [
        json.loads(line.removeprefix("MAILTIDAY TRACE "))
        for line in stream.getvalue().splitlines() if line.startswith("MAILTIDAY TRACE ")
    ]
    assert any(record["event"] == "MCP INITIALIZED" for record in records)
    assert any(record["event"] == "MCP TOOL DISCOVERY" for record in records)
    consumed = [record for record in records if record["event"] == "MCP RESULT CONSUMED"]
    assert [record.get("messages") for record in consumed if record["model"] == "fetch_unread"] == [3, 2]
    assert all(any(
        invocation["event"] == "MCP TOOL INVOCATION"
        and invocation["request_id"] == result["request_id"]
        for invocation in records
    ) for result in consumed)
    assert "Statement balance" not in stream.getvalue()
    print("RESULT: PASS - MCP results drive mailbox behavior; the trace never claims initialization alone is tool use.")


# ══════════════ runner ══════════════

if __name__ == "__main__":
    tests = sorted((n, f) for n, f in globals().items() if n.startswith("test_") and callable(f))
    passed = failed = skipped = 0
    for name, fn in tests:
        t = time.time()
        try:
            fn()
            print(f"PASS  {name}  ({time.time() - t:.1f}s)")
            passed += 1
        except Skip as e:
            print(f"SKIP  {name}  ({e})")
            skipped += 1
        except Exception as e:                                  # noqa: BLE001
            print(f"FAIL  {name}\n      {type(e).__name__}: {e}")
            failed += 1
    print(f"\n{passed} passed, {failed} failed, {skipped} skipped")
    sys.exit(1 if failed else 0)
