from __future__ import annotations

import asyncio
import imaplib
import json
from email.message import EmailMessage
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from requests import ConnectionError

from providers.outlook import client as outlook_client
from providers.outlook import credentials as outlook_credentials
from providers.outlook import setup
from providers.outlook.credentials import OutlookCredentialAdapter
from utils.credential_store import AccountAuthError, AuthorizationRevoked, CredentialStore, TemporaryAuthError

CLIENT_ID = "11111111-1111-1111-1111-111111111111"
EMAIL = "user@outlook.com"
ACCOUNT_ID = "synthetic.account"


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
def fake_outlook(monkeypatch):
    instances = []
    message = EmailMessage()
    message["From"] = "sender@example.test"
    message["Subject"] = "Outlook message"
    message.set_content("Test")

    class FakeIMAP:
        def __init__(self, host, port, ssl, ssl_context, timeout):
            self.host, self.port, self.ssl, self.context = host, port, ssl, ssl_context
            self.oauth2_login = Mock()
            self.select_folder = Mock(return_value={b"UIDVALIDITY": 123})
            self.noop = Mock()
            self.logout = Mock()
            self.idle_done = Mock()
            self.shutdown = Mock()
            self.search = Mock(return_value=[42])
            self.fetch = Mock(return_value={42: {b"BODY[]": message.as_bytes()}})
            self.add_flags = Mock()
            self.remove_flags = Mock()
            instances.append(self)

    monkeypatch.setattr(outlook_client, "IMAPClient", FakeIMAP)
    return instances


@pytest.fixture
def fake_msal(monkeypatch):
    state = {"interactive": {"access_token": "candidate-token"},
             "silent": {"access_token": "refreshed-token"}, "account_count": 1, "rotate": False}

    def application(credential):
        def interactive(*args, **kwargs):
            credential.cache.deserialize(json.dumps({"RefreshToken": {"synthetic": {
                "client_id": CLIENT_ID, "home_account_id": ACCOUNT_ID, "secret": "refresh-secret",
            }}}))
            return state["interactive"]

        def silent(*args, **kwargs):
            if isinstance(state["silent"], Exception):
                raise state["silent"]
            if state["rotate"]:
                credential.cache.deserialize(json.dumps({"RefreshToken": {"synthetic": {
                    "client_id": CLIENT_ID, "home_account_id": ACCOUNT_ID, "secret": "rotated-secret",
                }}}))
                credential.cache.has_state_changed = True
            return state["silent"]

        accounts = [{"home_account_id": ACCOUNT_ID, "username": EMAIL}] * state["account_count"]
        return SimpleNamespace(
            acquire_token_interactive=interactive,
            acquire_token_silent_with_error=silent,
            get_accounts=lambda: accounts,
        )

    monkeypatch.setattr(setup, "application", application)
    monkeypatch.setattr(outlook_credentials, "application", application)
    return state


def test_outlook_candidate_and_refresh_use_protected_cache(store, fake_outlook, fake_msal):
    setup.connect_account(EMAIL, CLIENT_ID, store=store)
    candidate = fake_outlook[-1]
    assert (candidate.host, candidate.port, candidate.ssl) == ("outlook.office365.com", 993, True)
    assert candidate.context.check_hostname
    candidate.oauth2_login.assert_called_once_with(EMAIL, "candidate-token")
    assert "candidate-token" not in store.path.read_text()
    assert "refresh-secret" not in store.path.read_text()

    account = store.accounts("outlook")[0]
    assert account.account_id == ACCOUNT_ID
    client = outlook_client.OutlookImapClient(account, store=store)
    try:
        assert client.connect()
        assert client.account_key == "outlook:" + ACCOUNT_ID
        fake_outlook[-1].oauth2_login.assert_called_once_with(EMAIL, "refreshed-token")
    finally:
        client.stop()


def test_denied_or_mismatched_microsoft_account_does_not_replace_credentials(store, fake_outlook, fake_msal):
    setup.connect_account(EMAIL, CLIENT_ID, store=store)
    previous = store.accounts("outlook")[0]
    fake_msal["interactive"] = {"error": "access_denied"}
    with pytest.raises(AccountAuthError):
        setup.connect_account(EMAIL, CLIENT_ID, store=store)
    fake_msal["interactive"] = {"access_token": "candidate-token"}
    fake_msal["account_count"] = 2
    with pytest.raises(AccountAuthError):
        setup.connect_account(EMAIL, CLIENT_ID, store=store)
    assert store.accounts("outlook")[0] == previous


def test_outlook_transient_failure_preserves_state_but_revocation_requires_reconnect(store, fake_outlook, fake_msal):
    setup.connect_account(EMAIL, CLIENT_ID, store=store)
    fake_msal["silent"] = ConnectionError("offline")
    with pytest.raises(TemporaryAuthError):
        store.login(OutlookCredentialAdapter(), ACCOUNT_ID)
    assert store.accounts("outlook")[0].status == "ready"
    fake_msal["silent"] = {"error": "invalid_grant"}
    with pytest.raises(AuthorizationRevoked):
        store.login(OutlookCredentialAdapter(), ACCOUNT_ID)
    assert store.accounts("outlook")[0].status == "needs_reconnect"


def test_refreshed_outlook_cache_is_persisted(store, fake_outlook, fake_msal):
    setup.connect_account(EMAIL, CLIENT_ID, store=store)
    fake_msal["rotate"] = True
    store.login(OutlookCredentialAdapter(), ACCOUNT_ID)
    fake_msal["rotate"] = False
    account = store.accounts("outlook")[0]
    raw = store._keyring().get_password(store._service("outlook"), store._key(account.credential_id))
    assert "rotated-secret" in raw
    assert "rotated-secret" not in store.path.read_text()


def test_imap_rejection_preserves_previous_outlook_connection(store, fake_outlook, fake_msal, monkeypatch):
    setup.connect_account(EMAIL, CLIENT_ID, store=store)
    previous = store.accounts("outlook")[0]
    original = outlook_client.IMAPClient

    def rejected(*args, **kwargs):
        client = original(*args, **kwargs)
        client.oauth2_login.side_effect = imaplib.IMAP4.error("rejected")
        return client

    monkeypatch.setattr(outlook_client, "IMAPClient", rejected)
    with pytest.raises(AccountAuthError):
        setup.connect_account(EMAIL, CLIENT_ID, store=store)
    assert store.accounts("outlook")[0] == previous


def test_outlook_discovery_and_actions_through_mcp(store, fake_outlook, fake_msal, monkeypatch):
    from gmail import imap_client
    from mcp import Client
    from mcp_servers.gmail_server import ImapBackend, build_server
    import utils.credential_store as credential_store

    setup.connect_account(EMAIL, CLIENT_ID, store=store)
    monkeypatch.setattr(credential_store, "CredentialStore", lambda: store)
    monkeypatch.setattr(imap_client, "get_all_imap_credentials", lambda **kwargs: [])
    imap_client.reset_imap_clients()
    try:
        backend = ImapBackend()
        key = "outlook:" + ACCOUNT_ID

        async def run():
            async with Client(build_server(backend)) as connection:
                listing = await connection.call_tool("list_accounts", {})
                fetched = await connection.call_tool("fetch_unread", {"account": key})
                marked = await connection.call_tool("mark_as_read", {"account": key, "message_id": "123.42"})
                return [json.loads(result.content[0].text) for result in (listing, fetched, marked)]

        listing, fetched, marked = asyncio.run(run())
        assert listing["account_emails"] == {key: EMAIL}
        assert fetched["messages"][0]["id"] == "123.42"
        assert marked["done"]
        fake_outlook[-1].add_flags.assert_called_once_with([42], [b"\\Seen"])
    finally:
        imap_client.reset_imap_clients()
