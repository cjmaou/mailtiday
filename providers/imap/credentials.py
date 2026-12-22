"""Protected credentials and connection settings for standard IMAP."""
from __future__ import annotations

from dataclasses import dataclass
import json
import re

from utils.credential_store import Account, ResolvedCredential


@dataclass(frozen=True)
class ImapCredentials:
    host: str
    port: int
    security: str
    username: str
    password: str

    def validate(self) -> None:
        if (not isinstance(self.host, str) or not self.host
                or not re.fullmatch(r"[A-Za-z0-9.:-]+", self.host)
                or type(self.port) is not int or not 1 <= self.port <= 65535
                or self.security not in ("tls", "starttls")
                or not isinstance(self.username, str) or not self.username
                or any(ord(char) < 32 or ord(char) == 127 for char in self.username)
                or not isinstance(self.password, str) or not self.password):
            raise ValueError("Invalid IMAP connection settings.")


class ImapCredentialAdapter:
    provider = "imap"
    reconnect_message = "Reconnect this account using --connect-imap."

    def from_serialized(self, method: str, secret: str) -> ImapCredentials:
        if method != "password":
            raise ValueError("Unsupported IMAP authentication method.")
        values = json.loads(secret)
        if not isinstance(values, dict) or set(values) != {"host", "port", "security", "username", "password"}:
            raise ValueError("Invalid IMAP credential fields.")
        credential = ImapCredentials(**values)
        credential.validate()
        return credential

    def to_serialized(self, method: str, credential: ImapCredentials) -> str:
        if method != "password" or not isinstance(credential, ImapCredentials):
            raise ValueError("Invalid IMAP credential.")
        credential.validate()
        return json.dumps({
            "host": credential.host,
            "port": credential.port,
            "security": credential.security,
            "username": credential.username,
            "password": credential.password,
        })

    def resolve(self, account: Account, credential: ImapCredentials) -> ResolvedCredential[ImapCredentials]:
        return ResolvedCredential(self.to_serialized(account.method, credential), credential)

    def remember(self, account: Account, credential: ImapCredentials) -> None:
        return None

    def forget(self, account_id: str, credential_id: str | None = None) -> None:
        return None
