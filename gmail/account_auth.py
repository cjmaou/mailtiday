"""One owner for Gmail connection methods, browser consent and protected tokens."""
from __future__ import annotations

from functools import partial
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import logging
import os
from pathlib import Path
import re
import time
from typing import Callable, Literal
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit
import webbrowser

from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from oauthlib.oauth2 import OAuth2Error
from requests import RequestException

from gmail import _embedded_oauth
from utils.credential_store import (
    Account, AccountAuthError, AuthorizationRevoked, CredentialStore,
    ReconnectRequired, ResolvedCredential, TemporaryAuthError,
)
from utils.runtime_paths import resolve_data_dir
from utils.runtime_mode import is_compiled_release
from utils.secrets_vault import protected_keyring

for _name in ("requests_oauthlib", "oauthlib", "google.auth", "google.oauth2"):
    logging.getLogger(_name).setLevel(logging.WARNING)
CLIENT_FILENAME = "google-oauth-client.json"
TOKEN_URI = "https://oauth2.googleapis.com/token"
SCOPES = ["https://mail.google.com/"]
SERVICE = "mailtiday_gmail_auth"
OAUTH_NOTICE = (
    "Google browser sign-in is currently unverified. Google may show a warning, limit access "
    "to configured test/personal users, or block sign-in. Testing authorizations have limited "
    "lifetimes and may require reconnection. App passwords remain an explicit alternative. "
    "This warning does not remove Google's access restrictions."
)
AuthMethod = Literal["oauth", "app_password"]
_credentials: dict[tuple[Path, str], tuple[str, Credentials]] = {}


def _access_token(credentials: Credentials) -> str:
    token = credentials.token
    if not isinstance(token, str) or not token:
        raise ReconnectRequired("Google returned no access token. Reconnect with Google.")
    return token


def _email(value: str) -> str:
    if not isinstance(value, str):
        raise AccountAuthError("A Gmail address must be text.")
    value = value.strip().casefold()
    if not re.fullmatch(r"[^@\s,\x00-\x1f]+@[^@\s,\x00-\x1f]+\.[^@\s,\x00-\x1f]+", value):
        raise AccountAuthError("Enter a valid Gmail or Google Workspace email address.")
    return value


def load_client_config(path: Path | None = None) -> dict:
    try:
        if path is None and is_compiled_release():
            if _embedded_oauth.CLIENT_CONFIG is None:
                raise AccountAuthError("Google sign-in is not configured in this release.")
            document = json.loads(_embedded_oauth.CLIENT_CONFIG)
        else:
            if path is None:
                default = Path(__file__).resolve().parents[1] / CLIENT_FILENAME
                path = Path(os.getenv("GMAIL_OAUTH_CLIENT_FILE", str(default))).expanduser()
            document = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise AccountAuthError(
            "Google sign-in is not configured. The publisher must supply a Google Desktop OAuth client; "
            "source developers may select it with GMAIL_OAUTH_CLIENT_FILE."
        ) from exc
    allowed = {
        "client_id", "client_secret", "project_id", "auth_uri", "token_uri",
        "redirect_uris", "auth_provider_x509_cert_url",
    }
    if not isinstance(document, dict) or set(document) != {"installed"}:
        raise AccountAuthError("OAuth configuration must contain only a public Google Desktop 'installed' client.")
    client = document["installed"]
    if (not isinstance(client, dict) or set(client) - allowed
            or not isinstance(client.get("client_id"), str)
            or not re.fullmatch(r"[A-Za-z0-9._-]+\.apps\.googleusercontent\.com", client["client_id"])
            or ("client_secret" in client and (
                not isinstance(client["client_secret"], str) or not client["client_secret"]
            ))
            or client.get("token_uri") != TOKEN_URI
            or client.get("auth_uri") not in {
                "https://accounts.google.com/o/oauth2/auth",
                "https://accounts.google.com/o/oauth2/v2/auth",
            }):
        raise AccountAuthError("Invalid Google Desktop OAuth client or unexpected credential fields/endpoints.")
    if "project_id" in client and (
        not isinstance(client["project_id"], str) or not re.fullmatch(r"[A-Za-z0-9-]+", client["project_id"])
    ):
        raise AccountAuthError("The Desktop OAuth project identifier must be public project metadata.")
    if ("auth_provider_x509_cert_url" in client
            and client["auth_provider_x509_cert_url"] != "https://www.googleapis.com/oauth2/v1/certs"):
        raise AccountAuthError("Unexpected Google certificate endpoint.")
    if "redirect_uris" in client:
        redirects = client["redirect_uris"]
        if not isinstance(redirects, list) or not redirects:
            raise AccountAuthError("Desktop OAuth redirect URIs must be loopback addresses.")
        for uri in redirects:
            if not isinstance(uri, str):
                raise AccountAuthError("Desktop OAuth redirect URIs must be loopback addresses.")
            try:
                parsed = urlsplit(uri)
            except ValueError as exc:
                raise AccountAuthError("Desktop OAuth redirect URIs must be loopback addresses.") from exc
            if (parsed.scheme != "http" or parsed.netloc not in {"localhost", "127.0.0.1", "[::1]"}
                    or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
                raise AccountAuthError("Desktop OAuth redirect URIs must be loopback addresses.")
    return document


class _LoopbackServer(HTTPServer):
    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(5)
        return connection, address


class _PublicClientRefreshRequest:
    def __init__(self, request):
        self.request = request

    def __call__(self, url, method="GET", body=None, headers=None, **kwargs):
        # google-auth requires a placeholder secret and otherwise sends it on refresh.
        if url == TOKEN_URI and method == "POST" and body:
            fields = parse_qsl(body.decode("utf-8"), keep_blank_values=True)
            if ("grant_type", "refresh_token") in fields and ("client_secret", "") in fields:
                body = urlencode([(key, value) for key, value in fields
                                  if (key, value) != ("client_secret", "")]).encode("utf-8")
        return self.request(url=url, method=method, body=body, headers=headers, **kwargs)


def browser_credentials(
    email: str | None, *, timeout: float = 180,
    open_browser: Callable[[str], bool] | None = None,
) -> Credentials:
    email = _email(email) if email else None
    scopes = SCOPES if email else [*SCOPES, "openid", "https://www.googleapis.com/auth/userinfo.email"]
    client_config = load_client_config()
    # google-auth-oauthlib indexes this field even for a public PKCE client.
    client_config["installed"].setdefault("client_secret", "")
    flow = InstalledAppFlow.from_client_config(
        client_config, scopes=scopes, autogenerate_code_verifier=True,
    )
    result: dict[str, str] = {}
    expected_state = ""

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass  # Authorization codes and state must never enter HTTP logs.

        def do_GET(self):
            try:
                parsed = urlsplit(self.path)
                query = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=10)
            except ValueError:
                self.send_error(400, "Invalid sign-in callback")
                return
            valid = (
                self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"
                and not parsed.scheme and not parsed.netloc and parsed.path == "/"
                and len(query.get("state", [])) == 1
                and hmac.compare_digest(query["state"][0].encode(), expected_state.encode())
            )
            if not valid:
                self.send_error(400, "Invalid sign-in callback")
                return
            if len(query.get("error", [])) == 1:
                result["error"] = "denied"
            elif len(query.get("code", [])) == 1 and query["code"][0]:
                result["code"] = query["code"][0]
            else:
                self.send_error(400, "Missing authorization result")
                return
            body = b"Sign-in response received. Return to MailTiday to finish checking the connection."
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

    try:
        with _LoopbackServer(("127.0.0.1", 0), Callback) as server:
            flow.redirect_uri = f"http://127.0.0.1:{server.server_port}/"
            options = {"access_type": "offline", "prompt": "consent select_account"}
            if email:
                options["login_hint"] = email
            url, expected_state = flow.authorization_url(**options)
            if not (open_browser(url) if open_browser else webbrowser.open(url, new=1, autoraise=True)):
                raise AccountAuthError("Could not open the system browser. Run from a desktop or explicitly choose an app password.")
            deadline = time.monotonic() + timeout
            while not result and time.monotonic() < deadline:
                server.timeout = min(1.0, max(0.01, deadline - time.monotonic()))
                server.handle_request()
            if result.get("error"):
                raise AccountAuthError("Google sign-in was denied or canceled. No connection was changed.")
            if "code" not in result:
                raise AccountAuthError("Google sign-in timed out. No connection was changed.")
            if client_config["installed"]["client_secret"]:
                flow.fetch_token(code=result["code"], timeout=30)
            else:
                flow.fetch_token(code=result["code"], timeout=30, include_client_id=True, client_secret=None)
            credentials = flow.credentials
    except OAuth2Error as exc:
        # The short OAuth error code is safe to show; descriptions and responses are not echoed.
        code = re.sub(r"[^a-z_]", "", str(exc.error or "unknown_error"))[:40]
        raise AccountAuthError(f"Google sign-in failed ({code}). No existing connection was changed.") from exc
    except Warning as exc:
        # oauthlib raises a bare Warning when the granted scopes differ from the requested ones.
        raise ReconnectRequired(
            "Google granted different permissions than requested. Reconnect and approve Gmail access."
        ) from exc
    except (OSError, RequestException, ValueError, KeyError, TypeError) as exc:
        raise AccountAuthError("Google sign-in failed. Retry consent; no existing connection was changed.") from exc
    granted = credentials.granted_scopes
    if granted is not None and not set(SCOPES) <= set(granted):
        raise ReconnectRequired("Gmail access was not granted. Reconnect and approve Gmail access.")
    if not credentials.refresh_token:
        raise ReconnectRequired("Google did not grant offline access. Reconnect with Google and approve consent.")
    _access_token(credentials)
    return credentials


def _browser_account_email(credentials: Credentials) -> str:
    try:
        with AuthorizedSession(credentials, auth_request=_PublicClientRefreshRequest(Request())) as session:
            response = session.get("https://openidconnect.googleapis.com/v1/userinfo", timeout=15)
            response.raise_for_status()
            identity = response.json()
        if (not isinstance(identity, dict) or identity.get("email_verified") is not True
                or not isinstance(identity.get("email"), str)):
            raise AccountAuthError("Google did not return a verified account address.")
        return _email(identity["email"])
    except (RequestException, RefreshError, TransportError, ValueError, TypeError) as exc:
        raise AccountAuthError("Could not identify the Google account; reconnect in the browser.") from exc


class GmailCredentialAdapter:
    provider = "gmail"
    reconnect_message = "Reconnect with Google using mailtiday --connect-gmail EMAIL --gmail-auth oauth."

    def __init__(self, root: Path):
        self.root = root

    def from_serialized(self, method: str, secret: str) -> Credentials | str:
        if method == "app_password":
            if not secret:
                raise ValueError("empty app password")
            return secret
        if method != "oauth":
            raise ValueError("unsupported Gmail authentication method")
        document = json.loads(secret)
        if not isinstance(document, dict):
            raise ValueError("OAuth credentials must be an object")
        credentials = Credentials.from_authorized_user_info(document, scopes=SCOPES)
        if credentials.token_uri != TOKEN_URI:
            raise ValueError("unexpected token endpoint")
        return credentials

    def to_serialized(self, method: str, credential: Credentials | str) -> str:
        if method == "app_password" and isinstance(credential, str) and credential:
            return credential
        if method == "oauth" and isinstance(credential, Credentials):
            return credential.to_json(strip=["token", "id_token"])
        raise ValueError("invalid Gmail credential")

    def resolve(self, account: Account, credential: Credentials | str) -> ResolvedCredential[Credentials | str]:
        if isinstance(credential, str):
            return ResolvedCredential(credential, credential)
        cached = _credentials.get((self.root, account.account_id))
        if cached is not None and cached[0] == account.credential_id and cached[1].valid:
            # Always deserialize the latest protected refresh token before reusing access.
            credential.token, credential.expiry = cached[1].token, cached[1].expiry
        changed = not credential.valid
        if changed:
            try:
                credential.refresh(partial(_PublicClientRefreshRequest(Request()), timeout=20))
            except RefreshError as exc:
                if exc.retryable:
                    raise TemporaryAuthError("Google temporarily rejected token refresh; retry on the next scan.") from exc
                details = exc.args[1] if len(exc.args) > 1 else None
                code = details.get("error") if isinstance(details, dict) else None
                if code is None and exc.args and isinstance(exc.args[0], str):
                    code = exc.args[0].split(":", 1)[0].strip()
                if code in ("invalid_grant", "invalid_token"):
                    raise AuthorizationRevoked(
                        "Google authorization expired or was revoked. Reconnect with Google: "
                        "mailtiday --connect-gmail EMAIL --gmail-auth oauth."
                    ) from exc
                raise AccountAuthError("Google rejected token refresh; check the OAuth configuration and retry.") from exc
            except (TransportError, RequestException) as exc:
                raise TemporaryAuthError("Google could not be reached; credentials are preserved for retry.") from exc
        return ResolvedCredential(_access_token(credential), credential, changed)

    def remember(self, account: Account, credential: Credentials | str) -> None:
        if isinstance(credential, Credentials):
            _credentials[(self.root, account.account_id)] = (account.credential_id, credential)

    def forget(self, account_id: str, credential_id: str | None = None) -> None:
        cached = _credentials.get((self.root, account_id))
        if cached is not None and (credential_id is None or cached[0] == credential_id):
            del _credentials[(self.root, account_id)]


class AccountAuthStore:
    def __init__(self, root: Path | None = None):
        self.root = (root or resolve_data_dir()).resolve()
        self.path = self.root / "accounts.json"
        self._store = CredentialStore(self.root, keyring_provider=lambda: protected_keyring())
        self._adapter = GmailCredentialAdapter(self.root)

    def accounts(self) -> list[Account]:
        return self._store.accounts("gmail")

    def activate(self, email: str, method: AuthMethod, secret: str) -> None:
        email = _email(email)
        self._store.activate(self._adapter, email, email, method, secret)

    def login(self, email: str) -> tuple[Account, str]:
        return self._store.login(self._adapter, _email(email))

    def forget_access_token(self, email: str, credential_id: str) -> None:
        self._store.forget_access_token(self._adapter, _email(email), credential_id)

    def credential_entries(self) -> list[tuple[str, str]]:
        return self._store.credential_entries("gmail")


def connect_account(email: str | None, method: AuthMethod = "oauth", *, password: str | None = None) -> str:
    from gmail.imap_client import GmailIMAPClient

    if method not in ("oauth", "app_password"):
        raise AccountAuthError("Choose Google sign-in or an app password explicitly.")
    credentials = browser_credentials(email) if method == "oauth" else None
    if email:
        email = _email(email)
    elif credentials is not None:
        email = _browser_account_email(credentials)
    else:
        raise AccountAuthError("A Gmail address is required for app-password authentication.")
    if method == "app_password" and not password:
        raise AccountAuthError("Enter a Google app password, not your Google account password.")
    candidate = GmailIMAPClient(
        email, password or "", auth_method=method,
        access_token_provider=partial(_access_token, credentials) if credentials is not None else None,
    )
    try:
        if not candidate.connect():
            raise AccountAuthError(candidate.auth_error or "Gmail rejected the candidate connection. Existing settings are unchanged.")
        secret = credentials.to_json(strip=["token", "id_token"]) if credentials is not None else password
        if secret is None:
            raise AccountAuthError("The candidate connection has no reusable credential.")
        AccountAuthStore().activate(email, method, secret)
        return email
    finally:
        candidate.stop()


def setup_account(email: str | None = None, method: AuthMethod | None = None) -> bool:
    import getpass

    if method is None:
        skip = "" if email else ", or skip [s]"
        choice = input(
            f"Sign in with Google [Enter/recommended], use an app password [p]{skip}: "
        ).strip().casefold()
        if choice == "s" and not email:
            print("Gmail sign-in skipped. Run mailtiday --connect-gmail later.")
            return False
        if choice not in ("", "p"):
            raise AccountAuthError("Choose Enter for Google sign-in or p for an app password.")
        method = "app_password" if choice == "p" else "oauth"
    # Google sign-in reports the chosen address itself; only app passwords need it typed.
    if not email and method == "app_password":
        email = input("Gmail / Google Workspace address (Enter to skip): ").strip()
        if not email:
            print("Gmail sign-in skipped. Run mailtiday --connect-gmail later.")
            return False
    password = None
    if method == "oauth":
        print(OAUTH_NOTICE)
    if method == "app_password":
        print("App passwords require an eligible Google account with 2-Step Verification and may be revoked.")
        password = getpass.getpass("Google app password (hidden): ").replace(" ", "").strip()
    email = connect_account(email, method, password=password)
    print(f"Connected account: {email}")
    print("Gmail connection tested and saved. Existing learning and other accounts are unchanged.")
    print("Processing still follows the active license's mailbox limits.")
    return True