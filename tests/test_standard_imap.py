from __future__ import annotations

import asyncio
import imaplib
import json
from email.message import EmailMessage
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from providers.imap import client as imap_module
from providers.imap.client import StandardImapClient
from providers.imap.credentials import ImapCredentialAdapter, ImapCredentials
from providers.imap.setup import connect_account
from utils.credential_store import Account, AccountAuthError, CredentialStore


@pytest.fixture
def store(tmp_path):
    values = {}
    keyring = SimpleNamespace(
        get_password=lambda service, key: values.get((service, key)),
        set_password=lambda service, key, value: values.__setitem__((service, key), value),
        delete_password=lambda service, key: values.pop((service, key)),
    )
    return CredentialStore(tmp_path, keyring_provider=lambda: keyring)


@pytest.fixture
def fake_imap(monkeypatch):
    instances = []
    message = EmailMessage()
    message["From"] = "sender@example.test"
    message["Subject"] = "Test"
    message.set_content("Test body")
    message.add_attachment(b"receipt", maintype="application", subtype="pdf", filename="receipt.pdf")

    class FakeIMAP:
        def __init__(self, host, port, ssl, ssl_context, timeout):
            self.host, self.port, self.ssl, self.context = host, port, ssl, ssl_context
            self.timeout = timeout
            self.validity = 123
            self.starttls = Mock()
            self.login = Mock()
            self.noop = Mock()
            self.idle_done = Mock()
            self.logout = Mock()
            self.shutdown = Mock()
            self.add_flags = Mock()
            self.remove_flags = Mock()
            instances.append(self)

        def select_folder(self, name, readonly=False):
            assert name == "INBOX"
            return {b"UIDVALIDITY": self.validity}

        def search(self, criteria):
            assert criteria == ["UNSEEN"]
            return [42]

        def fetch(self, uids, fields):
            assert uids == [42]
            assert fields == ["BODY.PEEK[]"]
            return {42: {b"BODY[]": message.as_bytes()}}

    monkeypatch.setattr(imap_module, "IMAPClient", FakeIMAP)
    return instances


@pytest.mark.parametrize("security", ["tls", "starttls"])
def test_connection_and_unread_processing_use_verified_tls(store, fake_imap, security):
    credential = ImapCredentials("mail.example.test", 993, security, "user", "private-password")
    connect_account("user@example.test", credential, store=store)
    candidate = fake_imap[-1]
    assert candidate.context.check_hostname
    assert candidate.context.verify_mode.name == "CERT_REQUIRED"
    assert candidate.ssl is (security == "tls")
    assert candidate.starttls.call_count == (security == "starttls")
    candidate.login.assert_called_once_with("user", "private-password")
    assert "private-password" not in store.path.read_text()

    account = store.accounts("imap")[0]
    client = StandardImapClient(account, store=store)
    try:
        messages = client.fetch_all_unread()
        assert [msg["id"] for msg in messages] == ["123.42"]
        assert messages[0].mcp_attachments == [{"index": 0}]
        assert client.get_attachment("123.42", 0)["data"] == b"receipt"
        assert client.mark_as_read("123.42")
        fake_imap[-1].add_flags.assert_called_once_with([42], [b"\\Seen"])
        fake_imap[-1].validity = 124
        assert not client.mark_as_unread("123.42")
        fake_imap[-1].remove_flags.assert_not_called()
        with pytest.raises(ValueError, match="UIDVALIDITY"):
            client.get_attachment("123.42", 0)
    finally:
        client.stop()


def test_failed_switch_preserves_existing_credential(store, fake_imap, monkeypatch):
    old = ImapCredentials("mail.example.test", 993, "tls", "user", "original")
    connect_account("user@example.test", old, store=store)
    previous = store.accounts("imap")[0]
    original = imap_module.IMAPClient

    def rejected(*args, **kwargs):
        client = original(*args, **kwargs)
        client.login.side_effect = imaplib.IMAP4.error("rejected")
        return client

    monkeypatch.setattr(imap_module, "IMAPClient", rejected)
    with pytest.raises(AccountAuthError):
        connect_account("user@example.test", ImapCredentials("mail.example.test", 993, "tls", "user", "new"), store=store)
    assert store.accounts("imap")[0] == previous
    _, serialized = store.login(ImapCredentialAdapter(), previous.account_id)
    assert json.loads(serialized)["password"] == "original"


def test_existing_gmail_metadata_is_backed_up_before_upgrade(store, fake_imap):
    original = json.dumps({"v": 1, "accounts": [{
        "email": "gmail@example.test", "method": "app_password",
        "credential_id": "a" * 32, "status": "ready",
    }]})
    store.path.write_text(original)
    connect_account(
        "user@example.test",
        ImapCredentials("mail.example.test", 993, "tls", "user", "private-password"),
        store=store,
    )
    backups = list(store.root.glob("accounts-v1-backup-*.json"))
    assert len(backups) == 1
    assert backups[0].read_text() == original
    assert json.loads(store.path.read_text())["v"] == 2
    assert {account.provider for account in store.accounts()} == {"gmail", "imap"}


@pytest.mark.parametrize("security", ["plain", "", "TLS"])
def test_insecure_or_unknown_connection_modes_are_rejected(store, fake_imap, security):
    with pytest.raises(AccountAuthError):
        connect_account("user@example.test", ImapCredentials("mail.example.test", 143, security, "user", "pw"), store=store)
    assert not fake_imap
    assert store.accounts() == []


def test_account_discovery_routes_generic_imap_through_mcp(store, fake_imap, monkeypatch):
    from mcp import Client
    from gmail import imap_client
    from mcp_servers.gmail_server import ImapBackend, build_server
    import utils.credential_store as credential_store

    connect_account(
        "user@example.test",
        ImapCredentials("mail.example.test", 993, "tls", "user", "private-password"),
        store=store,
    )
    monkeypatch.setattr(credential_store, "CredentialStore", lambda: store)
    monkeypatch.setattr(imap_client, "get_all_imap_credentials", lambda **kwargs: [])
    imap_client.reset_imap_clients()
    try:
        backend = ImapBackend()

        async def run():
            async with Client(build_server(backend)) as connection:
                listing = await connection.call_tool("list_accounts", {})
                fetched = await connection.call_tool("fetch_unread", {"account": "imap:user@example.test"})
                marked = await connection.call_tool(
                    "mark_as_read", {"account": "imap:user@example.test", "message_id": "123.42"},
                )
                return [json.loads(result.content[0].text) for result in (listing, fetched, marked)]

        listing, fetched, marked = asyncio.run(run())
        assert listing["accounts"] == ["imap:user@example.test"]
        assert listing["account_emails"] == {"imap:user@example.test": "user@example.test"}
        assert fetched["messages"][0]["id"] == "123.42"
        assert marked["done"]
        fake_imap[-1].add_flags.assert_called_once_with([42], [b"\\Seen"])
    finally:
        imap_client.reset_imap_clients()


@pytest.mark.parametrize(
    ("limit", "expected"),
    [
        (1, ["imap:imap@example.test"]),
        (None, ["imap:imap@example.test", "gmail@example.test", "legacy@example.test", "outlook:outlook-id"]),
    ],
)
def test_account_discovery_preserves_order_and_applies_limit_across_providers(store, monkeypatch, limit, expected):
    from gmail import imap_client
    from gmail.ports import mailbox_key
    import utils.credential_store as credential_store

    store._save([
        Account("imap@example.test", "password", "a" * 32, provider="imap", account_id="imap@example.test"),
        Account("gmail@example.test", "app_password", "b" * 32, provider="gmail", account_id="gmail@example.test"),
        Account("outlook@example.test", "oauth", "c" * 32, provider="outlook", account_id="outlook-id"),
    ])
    gmail_credentials = [
        {"email": address, "app_password": "password", "imap_server": "imap.gmail.com"}
        for address in ("gmail@example.test", "legacy@example.test")
    ]
    monkeypatch.setattr(credential_store, "CredentialStore", lambda: store)
    monkeypatch.setattr(imap_client, "get_all_imap_credentials", lambda **kwargs: gmail_credentials)
    monkeypatch.setattr(imap_client, "_get_license_max_accounts", lambda: limit)
    imap_client.reset_imap_clients()
    try:
        assert [mailbox_key(client) for client in imap_client.get_imap_clients()] == expected
        assert len(store.accounts()) == 3
    finally:
        imap_client.reset_imap_clients()


def test_real_download_node_uses_generic_imap_attachment(store, fake_imap, tmp_path, monkeypatch):
    from gmail import download

    connect_account(
        "user@example.test",
        ImapCredentials("mail.example.test", 993, "tls", "user", "private-password"),
        store=store,
    )
    client = StandardImapClient(store.accounts("imap")[0], store=store)
    mark = Mock(return_value=True)
    monkeypatch.setattr(download, "mark_email_read", mark)
    try:
        message = client.fetch_all_unread()[0]
        node = download.create_download_node(SimpleNamespace(service=client), SimpleNamespace(receipts_dir=tmp_path))
        result = node({"classified": [{
            "id": message["id"], "msg": message, "action": "download", "has_attachment": True,
        }]})
        assert len(result["receipt_paths"]) == 1
        assert (tmp_path / "receipt.pdf").read_bytes() == b"receipt"
        mark.assert_called_once()
    finally:
        client.stop()


def test_qualified_ids_sort_by_uid_for_undated_messages():
    from gmail.fetch import sort_newest_first

    messages = []
    for reference in ("123.1", "123.20", "123.3"):
        message = EmailMessage()
        message["id"] = reference
        messages.append(message)
    assert [message["id"] for message in sort_newest_first(messages)] == ["123.20", "123.3", "123.1"]
