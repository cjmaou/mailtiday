from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import threading
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen, Request
from urllib.error import HTTPError

from google.auth.exceptions import RefreshError, TransportError
from google.oauth2.credentials import Credentials
from imapclient.exceptions import LoginError
from keyring.errors import KeyringError
import pytest

from gmail import account_auth as auth
from gmail import imap_client

EMAIL = "first@example.com"


@pytest.fixture
def auth_env(monkeypatch, tmp_path):
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(auth, "_credentials", {})
    values = {}
    keyring = SimpleNamespace(
        get_password=lambda service, name: values.get((service, name)),
        set_password=lambda service, name, value: values.__setitem__((service, name), value),
        delete_password=lambda service, name: values.pop((service, name)),
    )
    monkeypatch.setattr(auth, "protected_keyring", lambda: keyring)
    monkeypatch.setattr(imap_client, "get_secret", lambda name, default="": default)
    monkeypatch.setattr(imap_client.socket, "setdefaulttimeout", Mock())
    return auth.AccountAuthStore(), keyring, values


@pytest.fixture(autouse=True)
def explain_scenario(request):
    print("TEST:", request.node.name.replace("_", " "))
    if request.function.__doc__:
        print("EXPECTED:", request.function.__doc__.strip())
    disabled = logging.root.manager.disable
    logging.disable(logging.NOTSET)
    try:
        yield
    finally:
        logging.disable(disabled)


def offline_credentials():
    return Credentials(
        "synthetic-access-token", refresh_token="synthetic-refresh-token",
        token_uri=auth.TOKEN_URI, client_id="test-desktop.apps.googleusercontent.com",
        client_secret="synthetic-public-desktop-value", scopes=auth.SCOPES,
        expiry=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1),
    )


@pytest.fixture
def native_imap(monkeypatch):
    connections = []

    class FakeIMAP:
        def __init__(self, host, ssl):
            self.host = host
            self._imap = SimpleNamespace(sock=None)
            self.login = Mock()
            self.oauth2_login = Mock()
            self.select_folder = Mock()
            self.noop = Mock()
            self.logout = Mock()
            self.shutdown = Mock()
            self.idle_done = Mock()
            connections.append(self)

    monkeypatch.setattr(imap_client, "IMAPClient", FakeIMAP)
    return connections


@pytest.mark.parametrize("outcome", ["success", "denied", "invalid-then-success", "missing-refresh", "public-client"])
@pytest.mark.parametrize("with_email", [True, False])
def test_browser_loopback_pkce_and_state(monkeypatch, oauth_client_file, caplog, outcome, with_email):
    print("TEST: Real loopback callback with Google OAuth/PKCE protocol construction, without contacting Google.")
    print("EXPECTED: Only the correct state/path/host can exchange a code; denied consent saves nothing; no callback codes in logs.")
    monkeypatch.setenv("GMAIL_OAUTH_CLIENT_FILE", str(oauth_client_file))
    if outcome == "public-client":
        document = json.loads(oauth_client_file.read_text())
        document["installed"].pop("client_secret")
        oauth_client_file.write_text(json.dumps(document))
    credentials = offline_credentials()
    fetches = []
    callbacks = []
    executor = ThreadPoolExecutor(max_workers=1)
    original_fetch_token = auth.InstalledAppFlow.fetch_token

    def exchange(flow, **kwargs):
        challenge = base64.urlsafe_b64encode(hashlib.sha256(flow.code_verifier.encode()).digest()).decode().rstrip("=")
        assert challenge == browser_query["code_challenge"][0]
        expected = {"code": "synthetic-private-code", "timeout": 30}
        if outcome == "public-client":
            expected.update(include_client_id=True, client_secret=None)
        assert kwargs == expected
        fetches.append(kwargs)
        flow.oauth2session.token = {
            "access_token": credentials.token, "refresh_token": credentials.refresh_token,
            "token_type": "Bearer", "expires_in": 3600, "scope": " ".join(browser_query["scope"]),
            "expires_at": datetime.now(timezone.utc).timestamp() + 3600,
        }
        if outcome == "missing-refresh":
            del flow.oauth2session.token["refresh_token"]
        if outcome == "public-client":
            token = flow.oauth2session.token.copy()
            request = Mock(return_value=SimpleNamespace(
                status_code=200,
                text=json.dumps(token),
                headers={},
                request=SimpleNamespace(url=auth.TOKEN_URI, headers={}, body=""),
            ))
            monkeypatch.setattr(flow.oauth2session, "request", request)
            original_fetch_token(flow, **kwargs)
            request_kwargs = request.call_args.kwargs
            assert request_kwargs["auth"] is None
            assert request_kwargs["data"]["client_id"] == flow.client_config["client_id"]
            assert request_kwargs["data"]["code_verifier"] == flow.code_verifier
            assert "client_secret" not in request_kwargs["data"]
        logging.getLogger("requests_oauthlib.oauth2_session").debug("synthetic-private-code")

    browser_query = {}

    def open_browser(url, **kwargs):
        assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
        browser_query.update(parse_qs(urlsplit(url).query))
        assert browser_query["code_challenge_method"] == ["S256"]
        assert browser_query["access_type"] == ["offline"]
        assert browser_query["scope"][0].split() == (
            auth.SCOPES if with_email else [*auth.SCOPES, "openid", "https://www.googleapis.com/auth/userinfo.email"]
        )
        assert browser_query.get("login_hint") == ([EMAIL] if with_email else None)
        redirect = browser_query["redirect_uri"][0]
        assert urlsplit(redirect).hostname == "127.0.0.1"

        def request_callback():
            if outcome == "invalid-then-success":
                for path, state in (
                    ("/wrong", browser_query["state"][0]), ("/", "wrong-state"), ("/", "wrong-\u2603"),
                ):
                    with pytest.raises(HTTPError) as response:
                        urlopen(redirect.rstrip("/") + path + "?" + urlencode({
                            "state": state, "code": "synthetic-private-code",
                        }), timeout=5)
                    assert response.value.code == 400
                    response.value.close()
                    assert not fetches
                with pytest.raises(HTTPError) as response:
                    urlopen(Request(redirect + "?" + urlencode({
                        "state": browser_query["state"][0], "code": "synthetic-private-code",
                    }), headers={"Host": "example.com"}), timeout=5)
                response.value.close()
                assert response.value.code == 400
                assert not fetches
            params = {"state": browser_query["state"][0]}
            params.update({"error": "access_denied"} if outcome == "denied" else {"code": "synthetic-private-code"})
            with urlopen(redirect + "?" + urlencode(params), timeout=5) as response:
                assert response.status == 200
                assert "synthetic-private-code" not in response.read().decode()

        callbacks.append(executor.submit(request_callback))
        return True

    monkeypatch.setattr(auth.webbrowser, "open", open_browser)
    monkeypatch.setattr(auth.InstalledAppFlow, "fetch_token", exchange)
    try:
        with caplog.at_level(logging.DEBUG):
            if outcome in ("denied", "missing-refresh"):
                with pytest.raises(auth.AccountAuthError, match="denied|offline"):
                    auth.browser_credentials(EMAIL if with_email else None, timeout=5)
                assert len(fetches) == (0 if outcome == "denied" else 1)
            else:
                result = auth.browser_credentials(EMAIL if with_email else None, timeout=5)
                assert result.refresh_token == credentials.refresh_token
                assert len(fetches) == 1
        for future in callbacks:
            future.result(timeout=5)
    finally:
        executor.shutdown(wait=True)
    assert "synthetic-private-code" not in caplog.text
    print("RESULT: PASS - real callback, validated state and S256 verifier, with no external sign-in or code logging.")


@pytest.mark.parametrize("browser_opened", [True, False])
def test_browser_timeout_or_unavailable(monkeypatch, oauth_client_file, browser_opened):
    """A missing browser or bounded callback timeout never attempts token exchange."""
    monkeypatch.setenv("GMAIL_OAUTH_CLIENT_FILE", str(oauth_client_file))
    monkeypatch.setattr(auth.webbrowser, "open", lambda *args, **kwargs: browser_opened)
    exchange = Mock()
    monkeypatch.setattr(auth.InstalledAppFlow, "fetch_token", exchange)
    with pytest.raises(auth.AccountAuthError, match="timed out|open the system browser"):
        auth.browser_credentials(EMAIL, timeout=0.01)
    exchange.assert_not_called()


def test_refresh_is_automatic_cached_and_vault_only(auth_env, monkeypatch):
    print("TEST: Automatic OAuth refresh and rotated refresh-token persistence.")
    print("EXPECTED: Access tokens stay in memory, refresh tokens stay in protected storage, repeated login reuses valid access.")
    store, _, values = auth_env
    original = offline_credentials()
    store.activate(EMAIL, "oauth", original.to_json(strip=["token", "id_token"]))
    calls = []

    def refresh(credentials, request):
        calls.append(request)
        assert request.keywords["timeout"] == 20
        credentials.token = "rotated-private-access"
        credentials._refresh_token = "rotated-private-refresh"
        credentials.expiry = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)

    monkeypatch.setattr(auth.Credentials, "refresh", refresh)
    assert store.login(EMAIL)[1] == "rotated-private-access"
    assert store.login(EMAIL)[1] == "rotated-private-access"
    assert len(calls) == 1
    assert "rotated-private-refresh" in next(iter(values.values()))
    assert "rotated-private-access" not in next(iter(values.values()))
    assert "rotated-private" not in store.path.read_text()
    print("RESULT: PASS - offline refresh, protected rotation and in-memory reuse; no user token file.")


def test_existing_v1_oauth_credential_refreshes_without_reconnection(auth_env, monkeypatch):
    store, _, values = auth_env
    revision = "a" * 32
    metadata = {"v": 1, "accounts": [{
        "email": EMAIL, "method": "oauth", "credential_id": revision, "status": "ready",
    }]}
    store.path.write_text(json.dumps(metadata))
    key = (auth.SERVICE, hashlib.sha256(str(store.root).encode()).hexdigest() + ":" + revision)
    values[key] = offline_credentials().to_json(strip=["token", "id_token"])

    def refresh(credentials, request):
        assert credentials.refresh_token == "synthetic-refresh-token"
        credentials.token = "new-access"
        credentials._refresh_token = "new-refresh"
        credentials.expiry = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)

    monkeypatch.setattr(auth.Credentials, "refresh", refresh)
    assert store.login(EMAIL)[1] == "new-access"
    assert json.loads(store.path.read_text()) == metadata
    assert json.loads(values[key])["refresh_token"] == "new-refresh"
    assert "new-access" not in values[key]


def test_slow_refresh_does_not_block_another_account(auth_env, monkeypatch):
    """Only the refreshing account is locked during network I/O."""
    store, _, _ = auth_env
    store.activate(EMAIL, "oauth", offline_credentials().to_json(strip=["token", "id_token"]))
    store.activate("other@example.com", "app_password", "other-password")
    started, release = threading.Event(), threading.Event()

    def refresh(credentials, request):
        started.set()
        assert release.wait(5)
        credentials.token = "new-access"
        credentials.expiry = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)

    monkeypatch.setattr(auth.Credentials, "refresh", refresh)
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(store.login, EMAIL)
        try:
            assert started.wait(5)
            second = executor.submit(store.login, "other@example.com")
            assert second.result(timeout=2)[1] == "other-password"
        finally:
            release.set()
        assert first.result(timeout=5)[1] == "new-access"


def test_refresh_uses_another_process_rotated_token(auth_env, monkeypatch):
    """Expired in-memory access never reuses a refresh token superseded by another process."""
    store, _, values = auth_env
    store.activate(EMAIL, "oauth", offline_credentials().to_json(strip=["token", "id_token"]))
    used = []

    def refresh(credentials, request):
        used.append(credentials.refresh_token)
        credentials.token = "new-access"
        credentials.expiry = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)

    monkeypatch.setattr(auth.Credentials, "refresh", refresh)
    store.login(EMAIL)
    auth._credentials[(store.root, EMAIL)][1].expiry = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1)
    key = next(iter(values))
    document = json.loads(values[key])
    document["refresh_token"] = "other-process-rotated-token"
    values[key] = json.dumps(document)
    store.login(EMAIL)
    assert used == ["synthetic-refresh-token", "other-process-rotated-token"]


@pytest.mark.parametrize("failure", ["revoked", "configuration", "retryable", "network"])
def test_refresh_failures_are_distinct_and_account_local(auth_env, monkeypatch, failure):
    """Revocation requires reconnection; transient errors preserve ready status; other accounts still work."""
    store, _, values = auth_env
    credentials = offline_credentials()
    store.activate(EMAIL, "oauth", credentials.to_json(strip=["token", "id_token"]))
    store.activate("other@example.com", "app_password", "other-private-password")
    before = dict(values)
    error = {
        "revoked": RefreshError("invalid_grant: synthetic-secret", {"error": "invalid_grant"}, retryable=False),
        "configuration": RefreshError("invalid_client: synthetic-secret", {"error": "invalid_client"}, retryable=False),
        "retryable": RefreshError("synthetic-secret", retryable=True),
        "network": TransportError("synthetic-secret"),
    }[failure]
    refresh = Mock(side_effect=error)
    monkeypatch.setattr(auth.Credentials, "refresh", refresh)
    expected = (
        auth.ReconnectRequired if failure == "revoked"
        else auth.AccountAuthError if failure == "configuration"
        else auth.TemporaryAuthError
    )
    with pytest.raises(expected) as result:
        store.login(EMAIL)
    assert "synthetic-secret" not in str(result.value)
    assert store.accounts()[0].status == ("needs_reconnect" if failure == "revoked" else "ready")
    assert values == before
    assert store.login("other@example.com")[1] == "other-private-password"
    if failure == "revoked":
        with pytest.raises(auth.ReconnectRequired):
            store.login(EMAIL)
        assert refresh.call_count == 1


@pytest.mark.parametrize("direction", ["oauth", "app_password"])
def test_switch_verifies_candidate_and_preserves_learning_and_trial(
    auth_env, monkeypatch, native_imap, direction,
):
    print("TEST: Switching a single account between browser OAuth and an app password.")
    print("EXPECTED: Readonly candidate connection before publishing; other account, learning and trial timestamps unchanged.")
    from learning.memory_store import MemoryStore

    store, _, values = auth_env
    store.activate(EMAIL, "app_password", "old-private-password")
    store.activate("other@example.com", "app_password", "other-private-password")
    memory = MemoryStore(store.root / "learning" / "memory.db")
    with memory.edit("rules") as records:
        records["rules"]["rule-1"] = {"user_correction": "preserve this"}
    trial = store.root / ".trial_state"
    trial.write_text('{"first_run_utc":"unchanged","hmac":"synthetic"}')
    if direction == "app_password":
        store.activate(EMAIL, "oauth", offline_credentials().to_json(strip=["token", "id_token"]))
    monkeypatch.setattr(auth, "browser_credentials", lambda email: offline_credentials())
    auth.connect_account(EMAIL, direction, password="new-private-password" if direction == "app_password" else None)
    connection = native_imap[-1]
    connection.select_folder.assert_called_once_with("INBOX", readonly=True)
    if direction == "oauth":
        connection.oauth2_login.assert_called_once_with(EMAIL, "synthetic-access-token")
        connection.login.assert_not_called()
    else:
        connection.login.assert_called_once_with(EMAIL, "new-private-password")
        connection.oauth2_login.assert_not_called()
    assert store.accounts()[0].method == direction
    assert store.login("other@example.com")[1] == "other-private-password"
    assert len(values) == 2
    assert memory.read("rules") == {"rule-1": {"user_correction": "preserve this"}}
    assert json.loads(trial.read_text())["first_run_utc"] == "unchanged"
    assert not any(token in store.path.read_text() for token in ("private-password", "synthetic-access", "synthetic-refresh"))
    print("RESULT: PASS - tested switch, no collateral account/data/trial changes, no secrets in accounts.json.")


def test_failed_candidate_preserves_previous_credentials_and_does_not_log_secrets(
    auth_env, native_imap, monkeypatch, caplog,
):
    """Rejected candidate passwords leave the old connection intact and are absent from errors/logs."""
    store, _, values = auth_env
    store.activate(EMAIL, "app_password", "working-password")
    original = store.path.read_bytes(), dict(values)

    class RejectIMAP:
        _imap = SimpleNamespace(sock=None)
        shutdown = Mock()

        def __init__(self, *args, **kwargs):
            pass

        def login(self, *args):
            raise LoginError("candidate-private-password")

    monkeypatch.setattr(imap_client, "IMAPClient", RejectIMAP)
    with pytest.raises(auth.AccountAuthError, match="IMAP connection failed"):
        auth.connect_account(EMAIL, "app_password", password="candidate-private-password")
    assert (store.path.read_bytes(), values) == original
    assert "candidate-private-password" not in caplog.text
    RejectIMAP.shutdown.assert_called_once()


def test_oauth_setup_identifies_account_without_manual_credentials(auth_env, native_imap, monkeypatch):
    store, _, _ = auth_env
    credentials = offline_credentials()
    monkeypatch.setattr(auth, "browser_credentials", lambda email: credentials if email is None else None)
    monkeypatch.setattr(auth, "_browser_account_email", lambda value: EMAIL)
    monkeypatch.setattr("builtins.input", lambda _: pytest.fail("unexpected credential prompt"))
    assert auth.setup_account(method="oauth")
    assert store.accounts()[0].email == EMAIL
    native_imap[-1].oauth2_login.assert_called_once_with(EMAIL, "synthetic-access-token")


@pytest.mark.parametrize("verified", [True, False])
def test_browser_account_identity_requires_verified_email(monkeypatch, verified):
    response = SimpleNamespace(raise_for_status=lambda: None,
                               json=lambda: {"email": EMAIL, "email_verified": verified})

    class Session:
        def __init__(self, credentials, auth_request):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def get(self, url, timeout):
            assert url == "https://openidconnect.googleapis.com/v1/userinfo"
            return response

    monkeypatch.setattr(auth, "AuthorizedSession", Session)
    if verified:
        assert auth._browser_account_email(offline_credentials()) == EMAIL
    else:
        with pytest.raises(auth.AccountAuthError, match="verified"):
            auth._browser_account_email(offline_credentials())


def test_failed_browser_identity_preserves_existing_credentials(auth_env, monkeypatch):
    store, _, values = auth_env
    store.activate(EMAIL, "app_password", "existing-password")
    before = store.path.read_bytes(), dict(values)
    monkeypatch.setattr(auth, "browser_credentials", lambda email: offline_credentials())
    monkeypatch.setattr(
        auth, "_browser_account_email",
        Mock(side_effect=auth.AccountAuthError("Could not identify the Google account")),
    )
    with pytest.raises(auth.AccountAuthError, match="identify"):
        auth.connect_account(None)
    assert (store.path.read_bytes(), values) == before


def test_atomic_activation_failure_restores_old_working_configuration(auth_env, monkeypatch):
    """Failed atomic publication removes staged secrets/temp files and keeps the previous credentials."""
    store, _, values = auth_env
    store.activate(EMAIL, "app_password", "working-password")
    original = store.path.read_bytes(), dict(values)
    monkeypatch.setattr(auth.os, "replace", Mock(side_effect=OSError("disk failure")))
    with pytest.raises(auth.AccountAuthError, match="Could not save"):
        store.activate(EMAIL, "app_password", "candidate-password")
    assert (store.path.read_bytes(), values) == original
    assert {item.name for item in store.root.iterdir()} == {"accounts.json", "gmail-auth.lock", "auth-locks"}


def test_metadata_merge_and_active_edition_cap(auth_env, monkeypatch):
    """Managed methods override legacy credentials without duplicates; Free caps the merged pool, not stored data."""
    store, _, _ = auth_env
    store.activate(EMAIL, "oauth", offline_credentials().to_json(strip=["token", "id_token"]))
    store.activate("third@example.com", "app_password", "third-private-password")
    legacy = {"GMAIL_EMAIL": "First@example.com,second@example.com", "GMAIL_APP_PASSWORD": "old-first,old-second"}
    monkeypatch.setattr(imap_client, "get_secret", lambda name, default="": legacy.get(name, default))
    monkeypatch.setattr(imap_client, "_get_license_max_accounts", lambda: 1)
    assert [item["email"] for item in imap_client.get_all_imap_credentials()] == [EMAIL]
    assert imap_client.get_all_imap_credentials()[0]["managed"] == "1"
    monkeypatch.setattr(imap_client, "_get_license_max_accounts", lambda: None)
    result = imap_client.get_all_imap_credentials()
    assert [item["email"] for item in result] == [EMAIL, "second@example.com", "third@example.com"]
    assert result[1]["app_password"] == "old-second"
    assert len(store.accounts()) == 2


@pytest.mark.parametrize("legacy", [False, True])
def test_live_switch_reconnects_only_target_client(auth_env, native_imap, legacy):
    """Live and legacy pool clients adopt the selected account's new method without disconnecting another account."""
    store, _, _ = auth_env
    if not legacy:
        store.activate(EMAIL, "app_password", "first-password")
    store.activate("other@example.com", "app_password", "other-password")
    first = imap_client.GmailIMAPClient(
        EMAIL, "legacy-password" if legacy else "", managed=not legacy, follow_account_config=True,
    )
    other = imap_client.GmailIMAPClient("other@example.com", "", managed=True)
    assert first.connect() and other.connect()
    store.activate(EMAIL, "app_password", "replacement-password")
    assert not first.is_connected()
    assert other.is_connected()
    assert first.ensure_connected()
    native_imap[-1].login.assert_called_once_with(EMAIL, "replacement-password")
    assert not native_imap[1].logout.called
    first.stop()
    other.stop()


@pytest.mark.parametrize("temporary_failure", [False, True])
def test_real_google_refresh_protocol_and_bounded_retries(auth_env, monkeypatch, caplog, temporary_failure):
    """Google's actual refresh parser rotates tokens or makes at most three timed attempts on 503."""
    from google.auth import _exponential_backoff

    store, _, values = auth_env
    store.activate(EMAIL, "oauth", offline_credentials().to_json(strip=["token", "id_token"]))
    requests = []

    def request(**kwargs):
        requests.append(kwargs)
        assert kwargs["url"] == auth.TOKEN_URI
        assert kwargs["timeout"] == 20
        assert kwargs["method"] == "POST"
        body = parse_qs(kwargs["body"].decode())
        assert body["grant_type"] == ["refresh_token"]
        assert body["refresh_token"] == ["synthetic-refresh-token"]
        result = {"error": "temporarily_unavailable"} if temporary_failure else {
            "access_token": "new-private-access", "refresh_token": "new-private-refresh",
            "expires_in": 3600, "token_type": "Bearer",
        }
        return SimpleNamespace(status=503 if temporary_failure else 200, data=json.dumps(result).encode())

    monkeypatch.setattr(auth, "Request", lambda: request)
    monkeypatch.setattr(_exponential_backoff.time, "sleep", lambda delay: None)
    with caplog.at_level(logging.DEBUG):
        if temporary_failure:
            with pytest.raises(auth.TemporaryAuthError):
                store.login(EMAIL)
            assert 1 <= len(requests) <= 3
            assert store.accounts()[0].status == "ready"
        else:
            assert store.login(EMAIL)[1] == "new-private-access"
            assert len(requests) == 1
            assert "new-private-refresh" in next(iter(values.values()))
            assert "new-private-access" not in next(iter(values.values()))
    assert not any(token in caplog.text for token in ("synthetic-refresh-token", "new-private-access", "new-private-refresh"))


@pytest.mark.parametrize("code", ["invalid_grant", "invalid_client"])
def test_real_google_refresh_error_classification(auth_env, monkeypatch, code):
    """Only a provider-confirmed invalid grant marks the account for reconnection."""
    store, _, values = auth_env
    store.activate(EMAIL, "oauth", offline_credentials().to_json(strip=["token", "id_token"]))
    before = dict(values)
    monkeypatch.setattr(
        auth, "Request",
        lambda: lambda **kwargs: SimpleNamespace(
            status=400, data=json.dumps({"error": code, "error_description": "private-detail"}).encode(),
        ),
    )
    expected = auth.ReconnectRequired if code == "invalid_grant" else auth.AccountAuthError
    with pytest.raises(expected) as result:
        store.login(EMAIL)
    assert "private-detail" not in str(result.value)
    assert store.accounts()[0].status == ("needs_reconnect" if code == "invalid_grant" else "ready")
    assert values == before


def test_refresh_storage_failure_is_reported_without_caching_unpersisted_access(auth_env, monkeypatch):
    """A failed refresh-token write leaves protected data unchanged and does not cache access."""
    store, keyring, values = auth_env
    store.activate(EMAIL, "oauth", offline_credentials().to_json(strip=["token", "id_token"]))
    before = dict(values)

    def refresh(credentials, request):
        credentials.token = "new-private-access"
        credentials._refresh_token = "new-private-refresh"
        credentials.expiry = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)

    monkeypatch.setattr(auth.Credentials, "refresh", refresh)
    monkeypatch.setattr(keyring, "set_password", Mock(side_effect=KeyringError("private-detail")))
    with pytest.raises(auth.AccountAuthError, match="saved") as result:
        store.login(EMAIL)
    assert "private-detail" not in str(result.value)
    assert values == before
    assert (store.root, EMAIL) not in auth._credentials
    assert store.accounts()[0].status == "ready"


def test_oauth_token_is_not_sent_to_arbitrary_imap_host(auth_env, native_imap):
    """OAuth credentials never reach an arbitrary IMAP endpoint."""
    client = imap_client.GmailIMAPClient(
        EMAIL, "", "example.com", auth_method="oauth", access_token_provider=lambda: "private-token",
    )
    assert not client.connect()
    assert "only be sent to imap.gmail.com" in client.auth_error
    assert not native_imap


def test_imap_rejection_forces_refresh_instead_of_reusing_a_stale_token(auth_env, native_imap, monkeypatch):
    """Gmail rejection evicts only this credential revision's cached access; the next scan refreshes without password fallback."""
    store, _, _ = auth_env
    store.activate(EMAIL, "oauth", offline_credentials().to_json(strip=["token", "id_token"]))
    refreshed = []

    def refresh(credentials, request):
        refreshed.append(True)
        credentials.token = "new-access"
        credentials.expiry = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)

    monkeypatch.setattr(auth.Credentials, "refresh", refresh)
    client = imap_client.GmailIMAPClient(EMAIL, "", managed=True)
    assert client.connect()
    original = imap_client.IMAPClient

    def reject(*args, **kwargs):
        connection = original(*args, **kwargs)
        connection.oauth2_login.side_effect = LoginError("must-not-log-the-token")
        return connection

    monkeypatch.setattr(imap_client, "IMAPClient", reject)
    assert not client.connect()
    assert len(refreshed) == 1
    assert "--connect-gmail" in client.auth_error
    monkeypatch.setattr(imap_client, "IMAPClient", original)
    assert client.connect()
    assert len(refreshed) == 2
    assert all(not connection.login.called for connection in native_imap)
    client.stop()


def test_obsolete_secret_cleanup_error_is_reported_without_claiming_switch_failed(auth_env, monkeypatch, caplog):
    """A committed switch remains usable if obsolete-secret cleanup fails, with a secret-free warning."""
    store, keyring, _ = auth_env
    store.activate(EMAIL, "app_password", "working-password")
    monkeypatch.setattr(keyring, "delete_password", Mock(side_effect=KeyringError("do-not-log-this-secret")))
    store.activate(EMAIL, "app_password", "replacement-password")
    assert store.login(EMAIL)[1] == "replacement-password"
    assert "obsolete protected credential" in caplog.text
    assert "do-not-log-this-secret" not in caplog.text


@pytest.mark.parametrize("extra", [
    {"refresh_token": "private-token"},
    {"token_uri": "https://example.com/token"},
    {"project_id": {"access_token": "private-token"}},
    {"redirect_uris": ["https://example.com/callback"]},
    {"redirect_uris": ["http://["]},
])
def test_public_client_rejects_tokens_and_non_google_endpoints(oauth_client_file, extra):
    """Release client metadata cannot include user tokens, nested credentials, remote redirects or foreign token endpoints."""
    document = json.loads(oauth_client_file.read_text())
    document["installed"].update(extra)
    oauth_client_file.write_text(json.dumps(document))
    with pytest.raises(auth.AccountAuthError):
        auth.load_client_config(oauth_client_file)

def test_public_client_without_secret_supports_pkce(oauth_client_file):
    """A Desktop public client needs PKCE, not an embedded client secret."""
    document = json.loads(oauth_client_file.read_text())
    document["installed"].pop("client_secret")
    oauth_client_file.write_text(json.dumps(document))

    client = auth.load_client_config(oauth_client_file)
    flow = auth.InstalledAppFlow.from_client_config(
        client, scopes=auth.SCOPES, autogenerate_code_verifier=True,
    )
    authorization_url, _ = flow.authorization_url()
    query = parse_qs(urlsplit(authorization_url).query)

    assert "client_secret" not in flow.client_config
    assert query["code_challenge_method"] == ["S256"]
    assert query["code_challenge"]


@pytest.mark.parametrize("client_secret", ["", "synthetic-desktop-secret"])
def test_refresh_preserves_client_authentication_method(tmp_path, monkeypatch, client_secret):
    credentials = Credentials(
        None, refresh_token="synthetic-refresh-token", token_uri=auth.TOKEN_URI,
        client_id="test-desktop.apps.googleusercontent.com", client_secret=client_secret,
        scopes=auth.SCOPES,
    )
    response = SimpleNamespace(
        status=200,
        data=json.dumps({"access_token": "new-access", "expires_in": 3600}).encode(),
    )
    request = Mock(return_value=response)
    monkeypatch.setattr(auth, "Request", lambda: request)
    adapter = auth.GmailCredentialAdapter(tmp_path)
    credentials = adapter.from_serialized("oauth", adapter.to_serialized("oauth", credentials))

    result = adapter.resolve(auth.Account(EMAIL, "oauth", "credential-id"), credentials)

    body = parse_qs(request.call_args.kwargs["body"].decode(), keep_blank_values=True)
    assert body["client_id"] == ["test-desktop.apps.googleusercontent.com"]
    assert body["grant_type"] == ["refresh_token"]
    if client_secret:
        assert body["client_secret"] == [client_secret]
    else:
        assert "client_secret" not in body
    assert result.value == "new-access"


def test_missing_publisher_config_is_explicit(monkeypatch, tmp_path):
    """Absent publisher configuration produces an actionable error, not password fallback or invented credentials."""
    monkeypatch.setenv("GMAIL_OAUTH_CLIENT_FILE", str(tmp_path / "missing.json"))
    with pytest.raises(auth.AccountAuthError, match="publisher"):
        auth.load_client_config()


def test_incomplete_google_credentials_are_not_activated(auth_env, monkeypatch, native_imap):
    """A missing access token cannot publish a partially usable Google connection."""
    store, _, values = auth_env
    store.activate(EMAIL, "app_password", "working-password")
    original = store.path.read_bytes(), dict(values)
    credentials = offline_credentials()
    credentials.token = None
    monkeypatch.setattr(auth, "browser_credentials", lambda email: credentials)
    with pytest.raises(auth.AccountAuthError):
        auth.connect_account(EMAIL)
    assert (store.path.read_bytes(), values) == original


def test_damaged_account_config_is_not_silently_reset(auth_env):
    """Unsupported configuration is preserved and reported explicitly, never reset to an empty account list."""
    store, _, _ = auth_env
    store.activate(EMAIL, "app_password", "working-password")
    store.path.write_text('{"v":99,"accounts":[]}')
    original = store.path.read_bytes()
    with pytest.raises(auth.AccountAuthError, match="restore accounts.json"):
        store.accounts()
    assert store.path.read_bytes() == original


def test_initial_setup_recommends_google_without_a_password_prompt(auth_env, monkeypatch, capsys):
    """Enter selects browser Google sign-in and never asks for the Google account password."""
    inputs = iter([EMAIL, ""])
    connect = Mock()
    monkeypatch.setattr("builtins.input", lambda prompt: next(inputs))
    monkeypatch.setattr("getpass.getpass", Mock(side_effect=AssertionError("password requested")))
    monkeypatch.setattr(auth, "connect_account", connect)
    assert auth.setup_account()
    connect.assert_called_once_with(EMAIL, "oauth", password=None)
    output = capsys.readouterr().out
    assert "tested and saved" in output
    assert auth.OAUTH_NOTICE in output


def test_cli_connects_only_requested_account(auth_env, monkeypatch):
    """The CLI routes only the selected account/method through centralized onboarding."""
    import release_main
    import sys

    connect = Mock()
    monkeypatch.setattr(release_main, "configure_runtime", lambda **kwargs: auth_env[0].root)
    monkeypatch.setattr(auth, "setup_account", connect)
    monkeypatch.setattr(sys, "argv", ["mailtiday", "--connect-gmail", EMAIL, "--gmail-auth", "oauth"])
    release_main.main()
    connect.assert_called_once_with(EMAIL, "oauth")


def test_first_connection_does_not_start_or_reset_the_trial(auth_env, monkeypatch, native_imap):
    """Credential onboarding authenticates readonly INBOX without initializing learning, quotas or trial state."""
    store, _, _ = auth_env
    monkeypatch.setattr(auth, "browser_credentials", lambda email: offline_credentials())
    auth.connect_account(EMAIL)
    assert not (store.root / ".trial_state").exists()
    assert not (store.root / ".free_usage").exists()
    assert not (store.root / "learning").exists()
    assert store.accounts()[0].method == "oauth"


def test_compiled_client_ignores_source_override(monkeypatch, tmp_path, oauth_client_file):
    """Compiled sign-in uses bundled publisher metadata, not a mutable source-only config override."""
    monkeypatch.setattr(auth, "is_compiled_release", lambda: True)
    monkeypatch.setattr(auth._embedded_oauth, "CLIENT_CONFIG", oauth_client_file.read_text())
    hostile = tmp_path / "other.json"
    hostile.write_text('{"refresh_token":"must-not-be-read"}')
    monkeypatch.setenv("GMAIL_OAUTH_CLIENT_FILE", str(hostile))
    assert auth.load_client_config() == json.loads(oauth_client_file.read_text())


def test_compiled_client_missing_or_invalid_is_explicit(monkeypatch):
    monkeypatch.setattr(auth, "is_compiled_release", lambda: True)
    for config in (None, "not json", '{"installed": {}}'):
        monkeypatch.setattr(auth._embedded_oauth, "CLIENT_CONFIG", config)
        with pytest.raises(auth.AccountAuthError):
            auth.load_client_config()


def test_vault_first_setup_uses_central_google_onboarding(auth_env, monkeypatch):
    """Fresh vault setup delegates to browser-first Gmail onboarding; only Telegram retains credential prompts."""
    from utils import secrets_vault

    _, keyring, _ = auth_env
    monkeypatch.delenv("GMAIL_EMAIL", raising=False)
    monkeypatch.setattr(secrets_vault, "_KEYRING_AVAILABLE", True)
    monkeypatch.setattr(secrets_vault, "_ensure_usable_backend", lambda: True)
    monkeypatch.setattr(secrets_vault, "protected_keyring", lambda: keyring)
    monkeypatch.setattr(secrets_vault, "_backend_name", lambda: "test protected backend")
    monkeypatch.setattr(secrets_vault, "_load_vault_blob", lambda **kwargs: {})
    monkeypatch.setattr(secrets_vault, "_cache", None)
    prompts = []

    def skip_telegram(prompt):
        prompts.append(prompt)
        assert "Telegram" in prompt
        return ""

    onboard = Mock(return_value=True)
    monkeypatch.setattr(auth, "setup_account", onboard)
    monkeypatch.setattr("builtins.input", skip_telegram)
    monkeypatch.setattr("getpass.getpass", skip_telegram)
    secrets_vault.setup_vault()
    onboard.assert_called_once_with()
    assert len(prompts) == 2


def test_app_password_setup_remains_explicit_without_oauth_notice(auth_env, monkeypatch, capsys):
    """App-password setup does not launch a browser or claim Google verification is needed."""
    connect = Mock()
    monkeypatch.setattr(auth, "connect_account", connect)
    monkeypatch.setattr(auth.webbrowser, "open", Mock(side_effect=AssertionError("browser opened")))
    monkeypatch.setattr("getpass.getpass", lambda prompt: "abcd efgh ijkl mnop")
    auth.setup_account(EMAIL, "app_password")
    connect.assert_called_once_with(EMAIL, "app_password", password="abcdefghijklmnop")
    assert auth.OAUTH_NOTICE not in capsys.readouterr().out
