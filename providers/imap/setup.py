"""Interactive setup for a standard IMAP mailbox."""
from __future__ import annotations

import getpass
import re

from providers.imap.client import StandardImapClient
from providers.imap.credentials import ImapCredentialAdapter, ImapCredentials
from utils.credential_store import Account, AccountAuthError, CredentialStore


def connect_account(address: str, credentials: ImapCredentials, *, store: CredentialStore | None = None) -> None:
    email = address.strip().casefold()
    if not re.fullmatch(r"[^@\s,\x00-\x1f]+@[^@\s,\x00-\x1f]+\.[^@\s,\x00-\x1f]+", email):
        raise AccountAuthError("Enter a valid mailbox address.")
    try:
        credentials.validate()
    except ValueError as exc:
        raise AccountAuthError("Enter valid IMAP settings and select TLS or STARTTLS.") from exc
    store = store or CredentialStore()
    adapter = ImapCredentialAdapter()
    candidate = StandardImapClient(
        Account(email=email, method="password", credential_id="", provider="imap", account_id=email),
        store=store, candidate=credentials,
    )
    try:
        if not candidate.connect():
            raise AccountAuthError(candidate.auth_error or "IMAP connection failed; existing settings are unchanged.")
        store.backup_legacy_metadata()
        store.activate(adapter, email, email, "password", adapter.to_serialized("password", credentials))
    finally:
        candidate.stop()


def setup_account(address: str) -> None:
    host = input("IMAP server hostname: ").strip()
    port_text = input("IMAP server port: ").strip()
    security = input("Security (tls or starttls): ").strip().lower()
    username = input("IMAP login username: ").strip()
    password = getpass.getpass("IMAP password or app password (hidden): ")
    try:
        port = int(port_text)
    except ValueError as exc:
        raise AccountAuthError("IMAP port must be an integer.") from exc
    print("Adding a non-Gmail account upgrades account metadata; older releases cannot read it.")
    connect_account(address, ImapCredentials(host, port, security, username, password))
    print("IMAP connection tested and saved. Existing accounts are unchanged.")
