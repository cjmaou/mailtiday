"""One owner for Gmail connection methods, browser consent and protected tokens."""
from __future__ import annotations

from dataclasses import dataclass
from functools import partial
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import time
from typing import Literal
from urllib.parse import parse_qs, urlsplit
import uuid
import webbrowser

from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from keyring.errors import KeyringError
from oauthlib.oauth2 import OAuth2Error
from requests import RequestException

from utils.file_lock import profile_file_lock
from utils.runtime_paths import resolve_data_dir
from utils.runtime_mode import is_compiled_release
from utils.secrets_vault import protected_keyring

logger = logging.getLogger(__name__)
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


class AccountAuthError(RuntimeError):
    """A connection was not established; previous configuration is preserved."""


class ReconnectRequired(AccountAuthError):
    pass


class TemporaryAuthError(AccountAuthError):
    pass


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
    if path is None:
        default = Path(__file__).resolve().parents[1] / CLIENT_FILENAME
        path = default if is_compiled_release() else Path(os.getenv("GMAIL_OAUTH_CLIENT_FILE", str(default))).expanduser()
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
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
            or not isinstance(client.get("client_secret"), str) or not client["client_secret"]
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


def browser_credentials(email: str, *, timeout: float = 180) -> Credentials:
    email = _email(email)
    flow = InstalledAppFlow.from_client_config(
        load_client_config(), scopes=SCOPES, autogenerate_code_verifier=True,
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
            url, expected_state = flow.authorization_url(
                access_type="offline", prompt="consent select_account", login_hint=email,
            )
            if not webbrowser.open(url, new=1, autoraise=True):
                raise AccountAuthError("Could not open the system browser. Run from a desktop or explicitly choose an app password.")
            deadline = time.monotonic() + timeout
            while not result and time.monotonic() < deadline:
                server.timeout = min(1.0, max(0.01, deadline - time.monotonic()))
                server.handle_request()
            if result.get("error"):
                raise AccountAuthError("Google sign-in was denied or canceled. No connection was changed.")
            if "code" not in result:
                raise AccountAuthError("Google sign-in timed out. No connection was changed.")
            flow.fetch_token(code=result["code"], timeout=30)
            credentials = flow.credentials
    except (OSError, OAuth2Error, RequestException, ValueError, KeyError, TypeError) as exc:
        raise AccountAuthError("Google sign-in failed. Retry consent; no existing connection was changed.") from exc
    if not credentials.refresh_token:
        raise ReconnectRequired("Google did not grant offline access. Reconnect with Google and approve consent.")
    _access_token(credentials)
    return credentials


@dataclass(frozen=True)
class Account:
    email: str
    method: AuthMethod
    credential_id: str
    status: str = "ready"


class AccountAuthStore:
    def __init__(self, root: Path | None = None):
        self.root = (root or resolve_data_dir()).resolve()
        self.path = self.root / "accounts.json"

    def _account_lock(self, email: str):
        digest = hashlib.sha256(_email(email).encode()).hexdigest()
        return profile_file_lock(self.root / "auth-locks" / (digest + ".lock"))

    def _load(self) -> list[Account]:
        if not self.path.exists():
            return []
        try:
            document = json.loads(self.path.read_text(encoding="utf-8"))
            if (not isinstance(document, dict) or set(document) != {"v", "accounts"}
                    or type(document["v"]) is not int or document["v"] != 1
                    or not isinstance(document["accounts"], list)):
                raise ValueError("invalid schema")
            accounts = []
            seen = set()
            for value in document["accounts"]:
                if not isinstance(value, dict) or set(value) != {"email", "method", "credential_id", "status"}:
                    raise ValueError("invalid account fields")
                address = _email(value["email"])
                if (address in seen or value["method"] not in ("oauth", "app_password")
                        or value["status"] not in ("ready", "needs_reconnect")
                        or not isinstance(value["credential_id"], str)
                        or not re.fullmatch(r"[a-f0-9]{32}", value["credential_id"])):
                    raise ValueError("invalid account")
                seen.add(address)
                accounts.append(Account(address, value["method"], value["credential_id"], value["status"]))
            return accounts
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise AccountAuthError("Gmail account configuration is invalid; restore accounts.json instead of resetting it.") from exc

    def accounts(self) -> list[Account]:
        with profile_file_lock(self.root / "gmail-auth.lock"):
            return self._load()

    def _save(self, accounts: list[Account]) -> None:
        from dataclasses import asdict
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.root, delete=False) as output:
                temporary = Path(output.name)
                json.dump({"v": 1, "accounts": [asdict(account) for account in accounts]}, output)
                output.flush()
                os.fsync(output.fileno())
            os.chmod(temporary, 0o600)
            os.replace(temporary, self.path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _key(self, credential_id: str) -> str:
        return hashlib.sha256(str(self.root).encode()).hexdigest() + ":" + credential_id

    def _replace(self, account: Account) -> None:
        accounts = self._load()
        self._save([
            account if item.email == account.email else item for item in accounts
        ] if any(item.email == account.email for item in accounts) else [*accounts, account])

    def activate(self, email: str, method: AuthMethod, secret: str) -> None:
        """Publish only after a candidate connection has been tested by the caller."""
        email = _email(email)
        if method not in ("oauth", "app_password") or not secret:
            raise AccountAuthError("A tested connection and nonempty credential are required.")
        with self._account_lock(email), profile_file_lock(self.root / "gmail-auth.lock"):
            previous = next((item for item in self._load() if item.email == email), None)
            account = Account(email, method, uuid.uuid4().hex)
            try:
                keyring = protected_keyring()
                keyring.set_password(SERVICE, self._key(account.credential_id), secret)
                try:
                    self._replace(account)
                except OSError:
                    keyring.delete_password(SERVICE, self._key(account.credential_id))
                    raise
                _credentials.pop((self.root, email), None)
                if previous is not None:
                    try:
                        keyring.delete_password(SERVICE, self._key(previous.credential_id))
                    except KeyringError:
                        logger.warning("Gmail connection switched, but an obsolete protected credential could not be removed.")
            except (KeyringError, OSError, RuntimeError) as exc:
                raise AccountAuthError("Could not save the tested Gmail connection in protected storage.") from exc

    def login(self, email: str) -> tuple[Account, str]:
        email = _email(email)
        with self._account_lock(email):
            account = next((item for item in self.accounts() if item.email == email), None)
            if account is None:
                raise AccountAuthError("This Gmail account is not configured.")
            if account.status == "needs_reconnect":
                raise ReconnectRequired("Reconnect with Google using mailtiday --connect-gmail EMAIL --gmail-auth oauth.")
            try:
                keyring = protected_keyring()
                raw = keyring.get_password(SERVICE, self._key(account.credential_id))
                if not raw:
                    raise ReconnectRequired("Gmail credentials are missing. Reconnect this account; no other account was changed.")
                if account.method == "app_password":
                    return account, raw
                cached = _credentials.get((self.root, email))
                document = json.loads(raw)
                if not isinstance(document, dict):
                    raise ValueError("OAuth credentials must be an object")
                credentials = Credentials.from_authorized_user_info(document, scopes=SCOPES)
                if cached is not None and cached[0] == account.credential_id and cached[1].valid:
                    # Another process may have rotated the protected refresh token.
                    credentials.token, credentials.expiry = cached[1].token, cached[1].expiry
                if credentials.token_uri != TOKEN_URI:
                    raise ValueError("unexpected token endpoint")
                if not credentials.valid:
                    try:
                        credentials.refresh(partial(Request(), timeout=20))
                    except RefreshError as exc:
                        if exc.retryable:
                            raise TemporaryAuthError("Google temporarily rejected token refresh; retry on the next scan.") from exc
                        with profile_file_lock(self.root / "gmail-auth.lock"):
                            self._replace(Account(email, account.method, account.credential_id, "needs_reconnect"))
                        raise ReconnectRequired(
                            "Google authorization expired or was revoked. Reconnect with Google: "
                            "mailtiday --connect-gmail EMAIL --gmail-auth oauth."
                        ) from exc
                    _access_token(credentials)
                    keyring.set_password(
                        SERVICE, self._key(account.credential_id),
                        credentials.to_json(strip=["token", "id_token"]),
                    )
                _credentials[(self.root, email)] = (account.credential_id, credentials)
                return account, _access_token(credentials)
            except (TransportError, RequestException) as exc:
                raise TemporaryAuthError("Google could not be reached; credentials are preserved for retry.") from exc
            except AccountAuthError:
                raise
            except (KeyringError, OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
                raise AccountAuthError("Gmail credentials could not be read, refreshed or saved; unlock or restore protected storage.") from exc

    def forget_access_token(self, email: str, credential_id: str) -> None:
        email = _email(email)
        with self._account_lock(email):
            cached = _credentials.get((self.root, email))
            if cached is not None and cached[0] == credential_id:
                del _credentials[(self.root, email)]

    def credential_entries(self) -> list[tuple[str, str]]:
        return [(SERVICE, self._key(account.credential_id)) for account in self.accounts()]


def connect_account(email: str, method: AuthMethod = "oauth", *, password: str | None = None) -> None:
    from gmail.imap_client import GmailIMAPClient

    email = _email(email)
    if method not in ("oauth", "app_password"):
        raise AccountAuthError("Choose Google sign-in or an app password explicitly.")
    credentials = browser_credentials(email) if method == "oauth" else None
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
    finally:
        candidate.stop()


def setup_account(email: str | None = None, method: AuthMethod | None = None) -> bool:
    import getpass

    email = email or input("Gmail / Google Workspace address (Enter to skip): ").strip()
    if not email:
        print("Gmail sign-in skipped. Run mailtiday --connect-gmail later.")
        return False
    if method is None:
        choice = input("Sign in with Google [Enter/recommended], or use an app password [p]: ").strip().casefold()
        if choice not in ("", "p"):
            raise AccountAuthError("Choose Enter for Google sign-in or p for an app password.")
        method = "app_password" if choice == "p" else "oauth"
    password = None
    if method == "oauth":
        print(OAUTH_NOTICE)
    if method == "app_password":
        print("App passwords require an eligible Google account with 2-Step Verification and may be revoked.")
        password = getpass.getpass("Google app password (hidden): ").replace(" ", "").strip()
    connect_account(email, method, password=password)
    print("Gmail connection tested and saved. Existing learning and other accounts are unchanged.")
    print("Processing still follows the active license's mailbox limits.")
    return True
