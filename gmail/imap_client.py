from __future__ import annotations

import email
import logging
import os
import socket
import threading
import time
from datetime import datetime, timedelta, timezone
from email.header import decode_header
from typing import Any, Callable, Dict, List, Optional

from imapclient import IMAPClient
from imapclient.exceptions import LoginError
from utils.env_loader import load_project_env  # noqa: F401
from utils.license import get_license

logger = logging.getLogger(__name__)


try:
    from utils.secrets_vault import get_secret
except ImportError:
    def get_secret(
        name: str,
        default: Optional[str] = None,
    ) -> Optional[str]:
        logger.warning(
            "utils.secrets_vault unavailable; reading %s "
            "from the environment instead",
            name,
        )
        return os.getenv(name, default)


try:
    from utils.privacy import mask_email
except ImportError:
    def mask_email(addr: str) -> str:
        if not addr or "@" not in addr:
            return "***"

        local, domain = addr.split("@", 1)

        if len(local) <= 2:
            masked_local = (
                local[0] + "*" * max(len(local) - 1, 1)
            )
        else:
            masked_local = (
                local[0]
                + "*" * (len(local) - 2)
                + local[-1]
            )

        return f"{masked_local}@{domain}"


_PEEK_FETCH_ITEM = "BODY.PEEK[]"
_PEEK_RESPONSE_KEY = b"BODY[]"

MAX_STALE_SECONDS = 180


def _get_license_max_accounts() -> Optional[int]:
    return get_license().max_accounts


class GmailIMAPClient:
    """Server-side IMAP backend; BODY.PEEK does not change read flags."""

    def __init__(
        self,
        email: str,
        app_password: str,
        imap_server: str = os.getenv(
            "GMAIL_IMAP_SERVER",
            "imap.gmail.com",
        ),
        *,
        auth_method: str = "app_password",
        access_token_provider: Optional[Callable[[], str]] = None,
        managed: bool = False,
        follow_account_config: bool = False,
    ):
        self.email = email
        self.app_password = app_password
        self.imap_server = imap_server
        self.auth_method = auth_method
        self._access_token_provider = access_token_provider
        self._managed = managed
        self._follow_account_config = managed or follow_account_config
        self._credential_id: Optional[str] = None
        self.auth_error: Optional[str] = None
        self.client: Optional[IMAPClient] = None
        self._running = False
        self._on_message_callback: Optional[Callable] = None
        self._pending_notification = False

        # No other IMAP command may interleave with an IDLE window.
        self._lock = threading.RLock()
        self._last_success_time = time.time()

    def set_message_callback(
        self,
        callback: Callable[[List[Any]], Any],
    ):
        self._on_message_callback = callback

    def connect(self) -> bool:
        with self._lock:
            logger.debug(
                "Connecting to %s as %s",
                self.imap_server,
                mask_email(self.email),
            )

            if self.client is not None:
                try:
                    self.client.idle_done()
                except Exception:
                    pass

                try:
                    self.client.logout()
                except Exception:
                    pass

                self.client = None

            try:
                from gmail.account_auth import AccountAuthError, AccountAuthStore

                secret = self.app_password
                account = None
                if self._follow_account_config and not self._managed:
                    self._managed = any(item.email == self.email.casefold() for item in AccountAuthStore().accounts())
                if self._managed:
                    account, secret = AccountAuthStore().login(self.email)
                    self.auth_method = account.method
                elif self.auth_method == "oauth":
                    if self._access_token_provider is None:
                        raise AccountAuthError("Google sign-in requires an access-token provider.")
                    secret = self._access_token_provider()
                if self.auth_method == "oauth" and self.imap_server != "imap.gmail.com":
                    raise AccountAuthError("Google access tokens may only be sent to imap.gmail.com.")
                socket.setdefaulttimeout(30.0)
                self.client = IMAPClient(
                    self.imap_server,
                    ssl=True,
                )

                sock = self.client._imap.sock

                if sock:
                    sock.settimeout(30.0)
                    sock.setsockopt(
                        socket.SOL_SOCKET,
                        socket.SO_KEEPALIVE,
                        1,
                    )

                    if hasattr(socket, "IPPROTO_TCP"):
                        if hasattr(socket, "TCP_KEEPIDLE"):
                            sock.setsockopt(
                                socket.IPPROTO_TCP,
                                socket.TCP_KEEPIDLE,
                                60,
                            )

                        if hasattr(socket, "TCP_KEEPINTVL"):
                            sock.setsockopt(
                                socket.IPPROTO_TCP,
                                socket.TCP_KEEPINTVL,
                                10,
                            )

                        if hasattr(socket, "TCP_KEEPCNT"):
                            sock.setsockopt(
                                socket.IPPROTO_TCP,
                                socket.TCP_KEEPCNT,
                                3,
                            )

                if self.auth_method == "oauth":
                    self.client.oauth2_login(self.email, secret)
                elif self.auth_method == "app_password":
                    self.client.login(self.email, secret)
                else:
                    raise AccountAuthError("Unknown Gmail authentication method; reconnect this account.")
                self.client.select_folder(
                    "INBOX",
                    readonly=True,
                )
                self._last_success_time = time.time()
                self._credential_id = account.credential_id if account is not None else None
                self.auth_error = None

                logger.debug(
                    "Connected to Gmail IMAP: %s",
                    mask_email(self.email),
                )
                return True

            except Exception as error:
                from gmail.account_auth import AccountAuthError

                if (isinstance(error, LoginError) and self.auth_method == "oauth"
                        and self._managed and account is not None):
                    try:
                        AccountAuthStore().forget_access_token(self.email, account.credential_id)
                    except OSError:
                        logger.error("Could not invalidate rejected access credentials; reconnect the Gmail account.")
                self.auth_error = (
                    str(error) if isinstance(error, AccountAuthError)
                    else f"IMAP connection failed ({type(error).__name__}); check connectivity or reconnect this account."
                )
                if isinstance(error, LoginError) and self.auth_method == "oauth":
                    self.auth_error = (
                        "Google rejected IMAP authorization; access will refresh on the next scan. "
                        "If needed, reconnect with Google: mailtiday --connect-gmail EMAIL --gmail-auth oauth."
                    )
                logger.error(
                    "Connection error for %s: %s",
                    mask_email(self.email),
                    self.auth_error,
                )
                if self.client is not None:
                    try:
                        self.client.shutdown()
                    except OSError:
                        logger.warning("Could not close the failed Gmail connection.")
                self.client = None
                return False

    def is_connected(self) -> bool:
        with self._lock:
            if not self.client:
                return False

            try:
                if self._follow_account_config:
                    from gmail.account_auth import AccountAuthStore
                    account = next(
                        (item for item in AccountAuthStore().accounts() if item.email == self.email.casefold()), None,
                    )
                    if account is not None and not self._managed:
                        return False
                    if self._managed and (
                        account is None or account.credential_id != self._credential_id or account.status != "ready"
                    ):
                        return False
                self.client.noop()
                return True
            except Exception:
                return False

    def list_all_message_ids(self) -> List[str]:
        with self._lock:
            if not self.is_connected() and not self.connect():
                return []

            try:
                uids = self.client.search(["ALL"])
                return [
                    str(uid)
                    for uid in sorted(
                        uids,
                        key=lambda value: int(value),
                        reverse=True,
                    )
                ]
            except Exception as error:
                logger.error(
                    "Error listing messages for %s: %s",
                    mask_email(self.email),
                    error,
                )
                return []

    def list_all_message_ids_with_dates(self) -> List[tuple]:
        with self._lock:
            if not self.is_connected() and not self.connect():
                return []

            try:
                uids = self.client.search(["ALL"])

                if not uids:
                    return []

                fetched = self.client.fetch(
                    uids,
                    ["INTERNALDATE"],
                )
                dated = []

                for uid in uids:
                    value = fetched.get(uid, {}).get(
                        b"INTERNALDATE"
                    )

                    if value is None:
                        value = fetched.get(uid, {}).get(
                            "INTERNALDATE"
                        )

                    try:
                        timestamp = (
                            value.timestamp()
                            if value is not None
                            else float(uid)
                        )
                    except (
                        AttributeError,
                        TypeError,
                        ValueError,
                        OverflowError,
                    ):
                        timestamp = float(uid)

                    dated.append((str(uid), timestamp))

                dated.sort(
                    key=lambda pair: pair[1],
                    reverse=True,
                )
                return dated

            except Exception as error:
                logger.error(
                    "Error listing dated messages for %s: %s",
                    mask_email(self.email),
                    error,
                )
                return [
                    (uid, float(uid))
                    for uid in self.list_all_message_ids()
                ]

    def fetch_message_for_browse(
        self,
        msg_id: Any,
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            if not self.is_connected() and not self.connect():
                return None

            try:
                response = self.client.fetch(
                    [int(msg_id)],
                    [_PEEK_FETCH_ITEM],
                )
                entry = response.get(int(msg_id), {})
                raw_bytes = entry.get(_PEEK_RESPONSE_KEY)

                if not raw_bytes:
                    raw_bytes = (
                        entry.get("BODY[]")
                        or entry.get(b"RFC822")
                    )

                if not raw_bytes:
                    return None

                msg = email.message_from_bytes(raw_bytes)

                def _decode_header_value(value):
                    if not value:
                        return ""

                    pieces = []

                    for part, encoding in decode_header(value):
                        if isinstance(part, bytes):
                            try:
                                pieces.append(
                                    part.decode(
                                        encoding or "utf-8",
                                        errors="replace",
                                    )
                                )
                            except LookupError:
                                pieces.append(
                                    part.decode(
                                        "utf-8",
                                        errors="replace",
                                    )
                                )
                        else:
                            pieces.append(part)

                    return "".join(pieces).strip()

                body_text = ""

                try:
                    if msg.is_multipart():
                        for part in msg.walk():
                            disposition = part.get(
                                "Content-Disposition",
                                "",
                            ).lower()

                            if (
                                part.get_content_type()
                                == "text/plain"
                                and not disposition.startswith(
                                    "attachment"
                                )
                            ):
                                payload = part.get_payload(
                                    decode=True
                                )

                                if payload:
                                    charset = (
                                        part.get_content_charset()
                                        or "utf-8"
                                    )
                                    body_text = payload.decode(
                                        charset,
                                        errors="replace",
                                    )
                                    break
                    else:
                        payload = msg.get_payload(decode=True)

                        if payload:
                            body_text = payload.decode(
                                msg.get_content_charset()
                                or "utf-8",
                                errors="replace",
                            )
                except Exception:
                    body_text = ""

                body_text = " ".join(
                    (body_text or "").split()
                )[:2000]

                return {
                    "id": str(msg_id),
                    "sender": _decode_header_value(
                        msg.get("From", "")
                    ),
                    "subject": (
                        _decode_header_value(
                            msg.get("Subject", "")
                        )
                        or "(No subject)"
                    ),
                    "date": msg.get("Date", ""),
                    "body": body_text,
                }

            except Exception as error:
                logger.error(
                    "Error fetching browse message %s "
                    "for %s: %s",
                    msg_id,
                    mask_email(self.email),
                    error,
                )
                return None

    def fetch_unread(self) -> List[Dict[str, Any]]:
        """Fetch unread messages without setting the Seen flag."""
        with self._lock:
            if not self.is_connected() and not self.connect():
                logger.error(
                    "Refusing fetch: connection unavailable for %s",
                    mask_email(self.email),
                )
                return []

            try:
                messages = []
                mailbox_status = self.client.select_folder("INBOX", readonly=True)
                uidvalidity = mailbox_status.get(b"UIDVALIDITY", mailbox_status.get("UIDVALIDITY", ""))
                uids = self.client.search(["UNSEEN"])

                if not uids:
                    return []

                logger.debug(
                    "[%s] UNSEEN search returned %d IDs",
                    mask_email(self.email),
                    len(uids),
                )

                raw_responses = self.client.fetch(
                    uids,
                    [_PEEK_FETCH_ITEM],
                )

                for uid, data in raw_responses.items():
                    if _PEEK_RESPONSE_KEY in data:
                        raw_bytes = data[_PEEK_RESPONSE_KEY]
                        msg = email.message_from_bytes(raw_bytes)
                        msg["id"] = str(uid)
                        msg._mailtiday_uidvalidity = str(uidvalidity or "")
                        messages.append(msg)

                logger.debug(
                    "[%s] Fetched %d unread messages",
                    mask_email(self.email),
                    len(messages),
                )
                return messages

            except Exception as error:
                logger.error(
                    "Error fetching unread messages for %s: %s",
                    mask_email(self.email),
                    error,
                )
                return []

    def fetch_unread_count(self) -> int:
        with self._lock:
            if not self.is_connected() and not self.connect():
                logger.error(
                    "Refusing count: connection unavailable for %s",
                    mask_email(self.email),
                )
                return 0

            try:
                uids = self.client.search(["UNSEEN"])
                return len(uids)
            except Exception as error:
                logger.error(
                    "Error counting unread messages for %s: %s",
                    mask_email(self.email),
                    error,
                )
                return 0

    def fetch_all_unread(self) -> List[Dict[str, Any]]:
        return self.fetch_unread()

    def fetch_recent(self, since: float) -> List[Dict[str, Any]]:
        """Fetch read and unread INBOX messages received since an epoch timestamp."""
        with self._lock:
            if not self.is_connected() and not self.connect():
                raise RuntimeError("IMAP connection unavailable for recent-mail reprocessing.")
            try:
                mailbox_status = self.client.select_folder("INBOX", readonly=True)
                uidvalidity = mailbox_status.get(b"UIDVALIDITY", mailbox_status.get("UIDVALIDITY", ""))
                since_date = datetime.fromtimestamp(float(since), timezone.utc).date() - timedelta(days=1)
                uids = self.client.search(["SINCE", since_date])
                if not uids:
                    return []
                responses = self.client.fetch(uids, [_PEEK_FETCH_ITEM, "INTERNALDATE"])
                messages = []
                for uid, data in responses.items():
                    raw_bytes = data.get(_PEEK_RESPONSE_KEY)
                    if not isinstance(raw_bytes, bytes):
                        continue
                    msg = email.message_from_bytes(raw_bytes)
                    if "id" in msg:
                        del msg["id"]
                    msg["id"] = str(uid)
                    msg._mailtiday_uidvalidity = str(uidvalidity or "")
                    internal_date = data.get(b"INTERNALDATE", data.get("INTERNALDATE"))
                    if internal_date is not None:
                        try:
                            msg._mailtiday_received_at = internal_date.timestamp()
                        except (AttributeError, TypeError, ValueError, OverflowError):
                            pass
                    messages.append(msg)
                return messages
            except Exception as error:
                logger.error("Recent-mail fetch failed for %s: %s", mask_email(self.email), error)
                raise RuntimeError("Could not fetch recent INBOX messages.") from error

    def _set_seen_flag(
        self,
        msg_id: Any,
        add: bool,
    ) -> bool:
        with self._lock:
            if not self.is_connected() and not self.connect():
                logger.error(
                    "Refusing flag change: "
                    "connection unavailable for %s",
                    mask_email(self.email),
                )
                return False

            try:
                uid = int(msg_id)
            except (TypeError, ValueError):
                logger.error(
                    "Invalid message id for flag change: %r",
                    msg_id,
                )
                return False

            try:
                self.client.select_folder(
                    "INBOX",
                    readonly=False,
                )

                try:
                    if add:
                        self.client.add_flags(
                            [uid],
                            [b"\\Seen"],
                        )
                    else:
                        self.client.remove_flags(
                            [uid],
                            [b"\\Seen"],
                        )
                finally:
                    self.client.select_folder(
                        "INBOX",
                        readonly=True,
                    )

                logger.debug(
                    "[%s] Marked message %s as %s",
                    mask_email(self.email),
                    msg_id,
                    "read" if add else "unread",
                )
                return True

            except Exception as error:
                logger.error(
                    "Error setting Seen=%s on message %s "
                    "for %s: %s",
                    add,
                    msg_id,
                    mask_email(self.email),
                    error,
                )
                return False

    def mark_as_read(self, msg_id: Any) -> bool:
        return self._set_seen_flag(msg_id, add=True)

    def mark_as_unread(self, msg_id: Any) -> bool:
        return self._set_seen_flag(msg_id, add=False)

    def idle_once(
        self,
        window_seconds: float = 10.0,
    ) -> bool:
        """Run one serialized IDLE window and deliver notifications."""
        with self._lock:
            try:
                stale = (
                    time.time() - self._last_success_time
                ) > MAX_STALE_SECONDS

                if stale and self.client is not None:
                    logger.warning(
                        "[%s] Stale IDLE connection; reconnecting",
                        mask_email(self.email),
                    )
                    self.disconnect()

                just_reconnected = False

                if not self.is_connected():
                    logger.debug(
                        "[%s] Re-establishing connection",
                        mask_email(self.email),
                    )

                    if not self.connect():
                        return False

                    just_reconnected = True

                if just_reconnected:
                    catchup_messages = self.fetch_unread()

                    if catchup_messages:
                        logger.debug(
                            "[%s] Catch-up found %d unread messages",
                            mask_email(self.email),
                            len(catchup_messages),
                        )

                        if self._on_message_callback:
                            self._on_message_callback(
                                catchup_messages
                            )

                self.client.idle()
                idle_start = time.time()
                got_new_mail = False

                while time.time() - idle_start < window_seconds:
                    remaining = (
                        window_seconds
                        - (time.time() - idle_start)
                    )

                    responses = self.client.idle_check(
                        timeout=min(
                            5.0,
                            max(remaining, 0.1),
                        )
                    )

                    if responses:
                        logger.debug(
                            "[%s] IDLE activity: %s",
                            mask_email(self.email),
                            responses,
                        )

                        has_new = any(
                            response[1] == b"EXISTS"
                            for response in responses
                            if len(response) > 1
                        )

                        if has_new:
                            got_new_mail = True
                            break

                self.client.idle_done()
                self._last_success_time = time.time()

                if got_new_mail:
                    unread_messages = self.fetch_unread()

                    if (
                        unread_messages
                        and self._on_message_callback
                    ):
                        self._on_message_callback(
                            unread_messages
                        )

                return got_new_mail or just_reconnected

            except Exception as error:
                logger.warning(
                    "[%s] Network drop during IDLE: %s",
                    mask_email(self.email),
                    error,
                )

                try:
                    self.client.idle_done()
                except Exception:
                    pass

                self.disconnect()
                return False

    def start_idle_listener(
        self,
        callback: Callable[[List[Any]], Any],
    ):
        self._on_message_callback = callback
        self._running = True

        logger.debug(
            "[%s] Starting IMAP IDLE listener",
            mask_email(self.email),
        )

        while self._running:
            try:
                with self._lock:
                    stale = (
                        time.time() - self._last_success_time
                    ) > MAX_STALE_SECONDS

                    if stale and self.client is not None:
                        logger.warning(
                            "[%s] Stale IDLE connection; reconnecting",
                            mask_email(self.email),
                        )
                        self.disconnect()

                    just_reconnected = False

                    if not self.is_connected():
                        logger.debug(
                            "[%s] Re-establishing connection",
                            mask_email(self.email),
                        )

                        if not self.connect():
                            time.sleep(10)
                            continue

                        just_reconnected = True

                    if just_reconnected:
                        catchup_messages = self.fetch_unread()

                        if (
                            catchup_messages
                            and self._on_message_callback
                        ):
                            self._on_message_callback(
                                catchup_messages
                            )

                    self.client.idle()
                    idle_start = time.time()

                    while self._running:
                        if time.time() - idle_start > 120:
                            break

                        responses = self.client.idle_check(
                            timeout=10.0
                        )

                        if responses:
                            logger.debug(
                                "IDLE activity detected: %s",
                                responses,
                            )

                            has_new = any(
                                response[1] == b"EXISTS"
                                for response in responses
                                if len(response) > 1
                            )

                            if has_new:
                                self._pending_notification = True
                                break

                    self.client.idle_done()
                    self._last_success_time = time.time()

                    if self._pending_notification:
                        self._pending_notification = False
                        unread_messages = self.fetch_unread()

                        if (
                            unread_messages
                            and self._on_message_callback
                        ):
                            self._on_message_callback(
                                unread_messages
                            )

            except Exception as error:
                logger.warning(
                    "[%s] Network drop during IDLE listener: %s",
                    mask_email(self.email),
                    error,
                )

                try:
                    self.client.idle_done()
                except Exception:
                    pass

                self.disconnect()
                time.sleep(5)

    def disconnect(self):
        with self._lock:
            if self.client:
                try:
                    self.client.logout()
                except Exception:
                    pass

                self.client = None
                logger.debug("Disconnected IMAP client")

    def stop(self):
        self._running = False

        with self._lock:
            try:
                if self.client:
                    self.client.idle_done()
            except Exception:
                pass

            self.disconnect()

    def ensure_connected(self) -> bool:
        return self.is_connected() or self.connect()

    def start_idle(self):
        if self._on_message_callback:
            self.start_idle_listener(
                self._on_message_callback
            )
        else:
            logger.error(
                "Cannot start IDLE: no message callback set"
            )


def get_all_imap_credentials(*, apply_account_limit: bool = True) -> List[Dict[str, str]]:
    """Read credentials for configured IMAP accounts."""
    from gmail.account_auth import AccountAuthStore

    managed = AccountAuthStore().accounts()
    emails_raw = get_secret("GMAIL_EMAIL", "") or ""
    passwords_raw = get_secret(
        "GMAIL_APP_PASSWORD",
        "",
    ) or ""
    imap_server = os.getenv(
        "GMAIL_IMAP_SERVER",
        "imap.gmail.com",
    )

    emails = [
        value.strip()
        for value in emails_raw.split(",")
        if value.strip()
    ]
    passwords = [
        value.strip()
        for value in passwords_raw.split(",")
        if value.strip()
    ]

    if not emails or not passwords:
        if not managed:
            logger.warning(
                "No Gmail connection configured; run mailtiday --connect-gmail."
            )
        emails = []
        passwords = []

    if len(emails) != len(passwords):
        logger.error(
            "GMAIL_EMAIL has %d addresses but "
            "GMAIL_APP_PASSWORD has %d passwords; "
            "using only the matched prefix",
            len(emails),
            len(passwords),
        )
        count = min(len(emails), len(passwords))
        emails = emails[:count]
        passwords = passwords[:count]

    credentials = {
        account_email.casefold(): {
            "email": account_email, "app_password": app_password, "imap_server": imap_server,
        }
        for account_email, app_password in zip(emails, passwords)
    }
    for account in managed:
        credentials[account.email] = {
            "email": account.email, "app_password": "", "imap_server": "imap.gmail.com",
            "auth_method": account.method, "managed": "1",
        }
    all_credentials = list(credentials.values())
    max_accounts = _get_license_max_accounts() if apply_account_limit else None

    if max_accounts is not None and len(all_credentials) > max_accounts:
        dropped = [
            mask_email(value["email"])
            for value in all_credentials[max_accounts:]
        ]
        logger.warning(
            "%d accounts configured; license permits %d. "
            "Ignoring: %s",
            len(all_credentials),
            max_accounts,
            ", ".join(dropped),
        )
        all_credentials = all_credentials[:max_accounts]
    return all_credentials


def get_imap_credentials() -> Optional[Dict[str, str]]:
    credentials = get_all_imap_credentials()
    return credentials[0] if credentials else None


_imap_clients: Dict[str, GmailIMAPClient] = {}
_imap_clients_lock = threading.RLock()


def get_imap_clients(
    force_reconnect: bool = False,
) -> List[GmailIMAPClient]:
    global _imap_clients

    if force_reconnect:
        reset_imap_clients()

    with _imap_clients_lock:
        if not _imap_clients:
            get_all_credentials = get_all_imap_credentials(apply_account_limit=False)
            for credentials in get_all_credentials:
                _imap_clients[credentials["email"]] = (
                    GmailIMAPClient(
                        email=credentials["email"],
                        app_password=credentials["app_password"],
                        imap_server=credentials["imap_server"],
                        auth_method=credentials.get("auth_method", "app_password"),
                        managed=credentials.get("managed") == "1",
                        follow_account_config=True,
                    )
                )

            from providers.imap.client import StandardImapClient
            from providers.outlook.client import OutlookImapClient
            from utils.credential_store import CredentialStore
            store = CredentialStore()
            accounts = store.accounts()
            for provider, client_type in (("imap", StandardImapClient), ("outlook", OutlookImapClient)):
                for account in accounts:
                    if account.provider != provider:
                        continue
                    client = client_type(account, store=store)
                    if client.account_key in _imap_clients:
                        raise ValueError("Duplicate mailbox account identity.")
                    _imap_clients[client.account_key] = client

            managed_keys = [
                account.email if account.provider == "gmail" else f"{account.provider}:{account.account_id}"
                for account in accounts
            ]
            ordered_keys = [credentials["email"] for credentials in get_all_credentials]
            next_key = None
            for key in reversed(managed_keys):
                if key not in _imap_clients:
                    continue
                if key not in ordered_keys:
                    index = ordered_keys.index(next_key) if next_key is not None else len(ordered_keys)
                    ordered_keys.insert(index, key)
                next_key = key
            max_accounts = _get_license_max_accounts()
            if max_accounts is not None and len(ordered_keys) > max_accounts:
                logger.warning(
                    "%d accounts configured; license permits %d. Ignoring %d additional accounts.",
                    len(ordered_keys), max_accounts, len(ordered_keys) - max_accounts,
                )
                ordered_keys = ordered_keys[:max_accounts]
            _imap_clients = {key: _imap_clients[key] for key in ordered_keys}

            if _imap_clients:
                logger.debug(
                    "Configured %d mail accounts: %s",
                    len(_imap_clients),
                    ", ".join(
                        mask_email(account_email)
                        for account_email in _imap_clients
                    ),
                )

        return list(_imap_clients.values())


def get_imap_client(
    email: Optional[str] = None,
    force_reconnect: bool = False,
) -> Optional[GmailIMAPClient]:
    clients = get_imap_clients(
        force_reconnect=force_reconnect
    )

    if not clients:
        return None

    if email:
        with _imap_clients_lock:
            return _imap_clients.get(email)

    return clients[0]


def reset_imap_clients():
    global _imap_clients

    with _imap_clients_lock:
        clients = list(_imap_clients.values())
        _imap_clients = {}

    for client in clients:
        try:
            client.stop()
        except Exception:
            logger.exception(
                "Failed to stop an IMAP client during reset"
            )


def reset_imap_client():
    reset_imap_clients()