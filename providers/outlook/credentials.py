"""Protected MSAL token cache for personal Outlook.com accounts."""
from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import uuid

import msal
from requests import RequestException

from utils.credential_store import (
    Account, AccountAuthError, AuthorizationRevoked, ReconnectRequired,
    ResolvedCredential, TemporaryAuthError,
)

logger = logging.getLogger(__name__)
logging.getLogger("msal").setLevel(logging.WARNING)

AUTHORITY = "https://login.microsoftonline.com/consumers"
SCOPES = ["https://outlook.office.com/IMAP.AccessAsUser.All"]


def validate_client_id(value: str) -> str:
    try:
        return str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Microsoft public-client ID must be a UUID.") from exc


@dataclass
class OutlookCredential:
    client_id: str
    cache: msal.SerializableTokenCache


def application(credential: OutlookCredential) -> msal.PublicClientApplication:
    return msal.PublicClientApplication(
        credential.client_id, authority=AUTHORITY, token_cache=credential.cache,
        timeout=20, enable_pii_log=False,
    )


class OutlookCredentialAdapter:
    provider = "outlook"
    reconnect_message = "Reconnect this account using --connect-outlook."

    def from_serialized(self, method: str, secret: str) -> OutlookCredential:
        if method != "oauth":
            raise ValueError("Unsupported Outlook authentication method.")
        values = json.loads(secret)
        if (not isinstance(values, dict) or set(values) != {"client_id", "cache"}
                or not isinstance(values["cache"], str)):
            raise ValueError("Invalid Outlook token cache.")
        cache = msal.SerializableTokenCache()
        cache.deserialize(values["cache"])
        return OutlookCredential(validate_client_id(values["client_id"]), cache)

    def to_serialized(self, method: str, credential: OutlookCredential) -> str:
        if method != "oauth" or not isinstance(credential, OutlookCredential):
            raise ValueError("Invalid Outlook credential.")
        return json.dumps({"client_id": validate_client_id(credential.client_id),
                           "cache": credential.cache.serialize()})

    def resolve(self, account: Account, credential: OutlookCredential) -> ResolvedCredential[OutlookCredential]:
        try:
            app = application(credential)
            accounts = app.get_accounts()
            matches = [item for item in accounts
                       if item.get("home_account_id") == account.account_id]
            if len(matches) != 1 or len(accounts) != 1:
                raise ReconnectRequired("Outlook token cache has an unexpected account. " + self.reconnect_message)
            result = app.acquire_token_silent_with_error(SCOPES, account=matches[0])
        except RequestException as exc:
            raise TemporaryAuthError("Microsoft could not be reached; credentials are preserved.") from exc
        if not result:
            raise ReconnectRequired("Outlook sign-in needs renewal. " + self.reconnect_message)
        if not isinstance(result, dict):
            raise AccountAuthError("Microsoft returned an invalid Outlook token response.")
        if result.get("error") == "invalid_grant":
            raise AuthorizationRevoked("Microsoft authorization expired or was revoked. " + self.reconnect_message)
        if result.get("error"):
            raise AccountAuthError("Microsoft could not refresh Outlook authorization; retry or reconnect.")
        token = result.get("access_token")
        if not isinstance(token, str) or not token:
            raise AccountAuthError("Microsoft returned no Outlook access token.")
        return ResolvedCredential(token, credential, credential.cache.has_state_changed)

    def remember(self, account: Account, credential: OutlookCredential) -> None:
        return None

    def forget(self, account_id: str, credential_id: str | None = None) -> None:
        return None
