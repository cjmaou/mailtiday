"""Browser setup for personal Outlook.com."""
from __future__ import annotations

import os
import re

import msal
from requests import RequestException

from providers.outlook.client import OutlookImapClient
from providers.outlook.credentials import (
    SCOPES, OutlookCredential, OutlookCredentialAdapter, application, validate_client_id,
)
from utils.credential_store import Account, AccountAuthError, CredentialStore


def connect_account(address: str, client_id: str, *, store: CredentialStore | None = None) -> None:
    email = address.strip().casefold()
    if not re.fullmatch(r"[^@\s,\x00-\x1f]+@[^@\s,\x00-\x1f]+\.[^@\s,\x00-\x1f]+", email):
        raise AccountAuthError("Enter a valid Outlook.com mailbox address.")
    try:
        credential = OutlookCredential(validate_client_id(client_id), msal.SerializableTokenCache())
        app = application(credential)
        result = app.acquire_token_interactive(
            SCOPES, login_hint=email, prompt="select_account", timeout=180, port=0,
        )
        if not isinstance(result, dict) or result.get("error"):
            raise AccountAuthError("Microsoft sign-in was canceled, denied or failed; no connection was changed.")
        token = result.get("access_token")
        accounts = app.get_accounts()
        if len(accounts) != 1 or str(accounts[0].get("username", "")).casefold() != email:
            raise AccountAuthError("Microsoft returned a different account; no connection was changed.")
        account_id = accounts[0].get("home_account_id")
        if not isinstance(account_id, str) or not account_id or not isinstance(token, str) or not token:
            raise AccountAuthError("Microsoft returned incomplete account information.")
        refresh = list(credential.cache.search(
            msal.TokenCache.CredentialType.REFRESH_TOKEN,
            query={"client_id": credential.client_id, "home_account_id": account_id},
        ))
        if not refresh:
            raise AccountAuthError("Microsoft did not grant offline access; reconnect and approve consent.")
    except RequestException as exc:
        raise AccountAuthError("Microsoft could not be reached; no connection was changed.") from exc
    except ValueError as exc:
        raise AccountAuthError("Microsoft sign-in configuration is invalid; no connection was changed.") from exc

    store = store or CredentialStore()
    adapter = OutlookCredentialAdapter()
    candidate = OutlookImapClient(
        Account(email=email, method="oauth", credential_id="", provider="outlook", account_id=account_id),
        store=store, candidate_token=token,
    )
    try:
        if not candidate.connect():
            raise AccountAuthError(candidate.auth_error or "Outlook IMAP connection failed.")
        store.backup_legacy_metadata()
        store.activate(adapter, account_id, email, "oauth", adapter.to_serialized("oauth", credential))
    finally:
        candidate.stop()


def setup_account(address: str) -> None:
    client_id = os.getenv("MAILTIDAY_OUTLOOK_CLIENT_ID", "").strip()
    if not client_id:
        raise AccountAuthError("Set MAILTIDAY_OUTLOOK_CLIENT_ID to the publisher's Microsoft public-client ID.")
    print("A browser will open for Microsoft sign-in. IMAP must be enabled in Outlook.com settings.")
    print("Adding a non-Gmail account upgrades account metadata; older releases cannot read it.")
    connect_account(address, client_id)
    print("Outlook connection tested and saved. Existing accounts are unchanged.")
