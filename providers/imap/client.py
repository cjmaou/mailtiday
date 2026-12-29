"""Standard IMAP mailbox using protected, provider-scoped credentials."""
from __future__ import annotations

import email
from email.header import decode_header, make_header
import imaplib
import logging
import re
import ssl
from datetime import datetime, timedelta, timezone
from typing import Any

from imapclient import IMAPClient

from gmail.imap_client import GmailIMAPClient
from providers.imap.credentials import ImapCredentialAdapter, ImapCredentials
from utils.credential_store import Account, AccountAuthError, CredentialStore
from utils.privacy import mask_email

logger = logging.getLogger(__name__)
_REF = re.compile(r"([1-9][0-9]*)\.([1-9][0-9]*)\Z")
_MAX_ATTACHMENT_BYTES = 15 * 1024 * 1024


def _uidvalidity(response: dict) -> int:
    value = response.get(b"UIDVALIDITY")
    if type(value) is not int or value <= 0:
        raise ValueError("IMAP server did not provide a valid UIDVALIDITY.")
    return value


def _reference(value: Any) -> tuple[int, int]:
    match = _REF.fullmatch(str(value))
    if match is None:
        raise ValueError("Invalid IMAP message reference.")
    return int(match.group(1)), int(match.group(2))


def _attachment_parts(msg: email.message.Message) -> list:
    return [part for part in msg.walk() if not part.is_multipart() and (
        part.get_filename() or part.get_content_disposition() == "attachment"
        or part.get_content_type().startswith("message/")
    )]


class StandardImapClient(GmailIMAPClient):
    def __init__(self, account: Account, *, store: CredentialStore | None = None,
                 candidate: ImapCredentials | None = None):
        super().__init__(account.email, "", imap_server="")
        self.account_key = account.provider + ":" + account.account_id
        self._account = account
        self._store = store or CredentialStore()
        self._adapter = ImapCredentialAdapter()
        self._candidate = candidate
        self._messages: dict[str, email.message.Message] = {}

    def connect(self) -> bool:
        with self._lock:
            if self.client is not None:
                self.disconnect()
            try:
                if self._candidate is not None:
                    credentials = self._candidate
                    credentials.validate()
                else:
                    account, serialized = self._store.login(self._adapter, self._account.account_id)
                    credentials = self._adapter.from_serialized(account.method, serialized)
                    self._account = account
                context = ssl.create_default_context()
                self.client = IMAPClient(
                    credentials.host, port=credentials.port, ssl=credentials.security == "tls",
                    ssl_context=context, timeout=30,
                )
                if credentials.security == "starttls":
                    self.client.starttls(ssl_context=context)
                self.client.login(credentials.username, credentials.password)
                _uidvalidity(self.client.select_folder("INBOX", readonly=True))
                self.auth_error = None
                return True
            except (AccountAuthError, OSError, ValueError, imaplib.IMAP4.error) as exc:
                self.auth_error = (
                    "IMAP connection failed; check the server, TLS certificate, credentials and network."
                )
                logger.warning("IMAP connection failed for %s (%s).", mask_email(self.email), type(exc).__name__)
                if self.client is not None:
                    try:
                        self.client.shutdown()
                    except (OSError, imaplib.IMAP4.error):
                        logger.warning("Could not close the failed IMAP connection.")
                    self.client = None
                return False

    def is_connected(self) -> bool:
        with self._lock:
            if self.client is None:
                return False
            try:
                if self._candidate is None:
                    current = next((account for account in self._store.accounts(self._account.provider)
                                    if account.account_id == self._account.account_id), None)
                    if (current is None or current.credential_id != self._account.credential_id
                            or current.status != "ready"):
                        return False
                self.client.noop()
                return True
            except (AccountAuthError, OSError, imaplib.IMAP4.error):
                return False

    def fetch_unread(self) -> list:
        with self._lock:
            if not self.ensure_connected():
                raise AccountAuthError(self.auth_error or "IMAP connection unavailable.")
            try:
                validity = _uidvalidity(self.client.select_folder("INBOX", readonly=True))
                uids = self.client.search(["UNSEEN"])
                if any(type(uid) is not int or uid <= 0 for uid in uids):
                    raise ValueError("IMAP server returned invalid message identifiers.")
                response = self.client.fetch(uids, ["BODY.PEEK[]"]) if uids else {}
                if set(response) != set(uids):
                    raise ValueError("IMAP search and fetch results differ; retry the scan.")
                messages = []
                cached = {}
                for uid, data in response.items():
                    raw = data.get(b"BODY[]")
                    if not isinstance(raw, bytes):
                        raise ValueError("IMAP server returned a message without its body.")
                    msg = email.message_from_bytes(raw)
                    if "id" in msg:
                        del msg["id"]
                    reference = f"{validity}.{int(uid)}"
                    msg["id"] = reference
                    msg.attachment_parts = [{"index": index} for index, _ in enumerate(_attachment_parts(msg))]
                    messages.append(msg)
                    cached[reference] = msg
                self._messages = cached
                return messages
            except (OSError, ValueError, imaplib.IMAP4.error) as exc:
                raise AccountAuthError("Could not fetch unread IMAP messages.") from exc

    def fetch_recent(self, since: float) -> list:
        """Fetch read and unread INBOX messages received since an epoch timestamp."""
        with self._lock:
            if not self.ensure_connected():
                raise AccountAuthError(self.auth_error or "IMAP connection unavailable.")
            try:
                validity = _uidvalidity(self.client.select_folder("INBOX", readonly=True))
                since_date = datetime.fromtimestamp(float(since), timezone.utc).date() - timedelta(days=1)
                uids = self.client.search(["SINCE", since_date])
                if any(type(uid) is not int or uid <= 0 for uid in uids):
                    raise ValueError("IMAP server returned invalid message identifiers.")
                response = self.client.fetch(uids, ["BODY.PEEK[]", "INTERNALDATE"]) if uids else {}
                if set(response) != set(uids):
                    raise ValueError("IMAP search and fetch results differ; retry the scan.")
                messages, cached = [], {}
                for uid, data in response.items():
                    raw = data.get(b"BODY[]")
                    if not isinstance(raw, bytes):
                        raise ValueError("IMAP server returned a message without its body.")
                    msg = email.message_from_bytes(raw)
                    if "id" in msg:
                        del msg["id"]
                    reference = f"{validity}.{int(uid)}"
                    msg["id"] = reference
                    msg._mailtiday_uidvalidity = str(validity)
                    msg.attachment_parts = [{"index": index} for index, _ in enumerate(_attachment_parts(msg))]
                    internal_date = data.get(b"INTERNALDATE", data.get("INTERNALDATE"))
                    if internal_date is not None:
                        try:
                            msg._mailtiday_received_at = internal_date.timestamp()
                        except (AttributeError, TypeError, ValueError, OverflowError):
                            pass
                    messages.append(msg)
                    cached[reference] = msg
                self._messages = cached
                return messages
            except (AccountAuthError, OSError, ValueError, imaplib.IMAP4.error) as exc:
                raise AccountAuthError("Could not fetch recent IMAP messages.") from exc

    def _set_seen_flag(self, msg_id: Any, add: bool) -> bool:
        with self._lock:
            try:
                expected, uid = _reference(msg_id)
                if not self.ensure_connected():
                    raise AccountAuthError(self.auth_error or "IMAP connection unavailable.")
                actual = _uidvalidity(self.client.select_folder("INBOX", readonly=False))
                try:
                    if actual != expected:
                        raise ValueError("Mailbox UIDVALIDITY changed; fetch the message again.")
                    if add:
                        self.client.add_flags([uid], [b"\\Seen"])
                    else:
                        self.client.remove_flags([uid], [b"\\Seen"])
                finally:
                    self.client.select_folder("INBOX", readonly=True)
                return True
            except (AccountAuthError, OSError, ValueError, imaplib.IMAP4.error) as exc:
                logger.warning("IMAP flag change failed for %s (%s).", mask_email(self.email), type(exc).__name__)
                return False

    def get_attachment(self, msg_id: str, index: int) -> dict:
        with self._lock:
            expected, _ = _reference(msg_id)
            if not self.ensure_connected():
                raise AccountAuthError(self.auth_error or "IMAP connection unavailable.")
            actual = _uidvalidity(self.client.select_folder("INBOX", readonly=True))
            if actual != expected:
                raise ValueError("Mailbox UIDVALIDITY changed; fetch the message again.")
            msg = self._messages.get(msg_id)
            if msg is None:
                raise ValueError("Message is not cached; fetch it again.")
            parts = _attachment_parts(msg)
            if type(index) is not int or not 0 <= index < len(parts):
                raise ValueError("Attachment index is invalid.")
            part = parts[index]
            data = part.get_payload(decode=True) or b""
            if len(data) > _MAX_ATTACHMENT_BYTES:
                raise ValueError("Attachment exceeds the maximum supported size.")
            filename = str(make_header(decode_header(part.get_filename() or f"attachment-{index}")))
            return {"filename": filename, "content_type": part.get_content_type(), "size": len(data), "data": data}
