"""Provider-independent account metadata and protected credential storage."""
from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import tempfile
from typing import Callable, Generic, Protocol, TypeVar
import uuid

from keyring.errors import KeyringError

from utils.file_lock import profile_file_lock
from utils.runtime_paths import resolve_data_dir

logger = logging.getLogger(__name__)
T = TypeVar("T")


class AccountAuthError(RuntimeError):
    """A connection was not established; previous configuration is preserved."""


class ReconnectRequired(AccountAuthError):
    pass


class TemporaryAuthError(AccountAuthError):
    pass


class AuthorizationRevoked(ReconnectRequired):
    """The provider confirmed that this authorization is no longer usable."""


@dataclass(frozen=True)
class Account:
    email: str
    method: str
    credential_id: str
    status: str = "ready"
    provider: str = "gmail"
    account_id: str = ""


@dataclass(frozen=True)
class ResolvedCredential(Generic[T]):
    value: str
    credential: T
    changed: bool = False


class CredentialAdapter(Protocol[T]):
    provider: str
    reconnect_message: str

    def from_serialized(self, method: str, secret: str) -> T: ...
    def to_serialized(self, method: str, credential: T) -> str: ...
    def resolve(self, account: Account, credential: T) -> ResolvedCredential[T]: ...
    def remember(self, account: Account, credential: T) -> None: ...
    def forget(self, account_id: str, credential_id: str | None = None) -> None: ...


class CredentialStore:
    def __init__(self, root: Path | None = None, *, keyring_provider: Callable | None = None):
        self.root = (root or resolve_data_dir()).resolve()
        self.path = self.root / "accounts.json"
        self._keyring_provider = keyring_provider

    def _keyring(self):
        if self._keyring_provider is not None:
            return self._keyring_provider()
        from utils.secrets_vault import protected_keyring
        return protected_keyring()

    def backup_legacy_metadata(self) -> None:
        with profile_file_lock(self.root / "gmail-auth.lock"):
            if not self.path.exists():
                return
            try:
                data = self.path.read_bytes()
                document = json.loads(data)
                if not isinstance(document, dict) or document.get("v") != 1:
                    return
                backup = self.root / f"accounts-v1-backup-{uuid.uuid4().hex}.json"
                descriptor = os.open(backup, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                try:
                    with os.fdopen(descriptor, "wb") as output:
                        output.write(data)
                        output.flush()
                        os.fsync(output.fileno())
                except OSError:
                    backup.unlink(missing_ok=True)
                    raise
            except (OSError, ValueError) as exc:
                raise AccountAuthError("Could not back up existing account metadata; no connection was changed.") from exc

    @staticmethod
    def _service(provider: str) -> str:
        if not isinstance(provider, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", provider):
            raise ValueError("invalid provider")
        return f"mailtiday_{provider}_auth"

    @staticmethod
    def _identity(account_id: str) -> str:
        if (not isinstance(account_id, str) or not account_id or len(account_id) > 1024
                or any(ord(char) < 32 or ord(char) == 127 for char in account_id)):
            raise ValueError("invalid account identity")
        return account_id

    def _account_lock(self, provider: str, account_id: str):
        self._service(provider)
        self._identity(account_id)
        # Keep the original Gmail lock name so old and new processes coordinate.
        identity = account_id if provider == "gmail" else provider + "\0" + account_id
        digest = hashlib.sha256(identity.encode()).hexdigest()
        return profile_file_lock(self.root / "auth-locks" / (digest + ".lock"))

    def _load(self) -> list[Account]:
        if not self.path.exists():
            return []
        try:
            document = json.loads(self.path.read_text(encoding="utf-8"))
            if (not isinstance(document, dict) or set(document) != {"v", "accounts"}
                    or type(document["v"]) is not int or document["v"] not in (1, 2)
                    or not isinstance(document["accounts"], list)):
                raise ValueError("invalid schema")
            accounts = []
            seen = set()
            for value in document["accounts"]:
                fields = {"email", "method", "credential_id", "status"}
                if document["v"] == 2:
                    fields |= {"provider", "account_id"}
                if not isinstance(value, dict) or set(value) != fields:
                    raise ValueError("invalid account fields")
                email = value["email"]
                if not isinstance(email, str):
                    raise ValueError("invalid email")
                email = email.strip().casefold()
                if not re.fullmatch(r"[^@\s,\x00-\x1f]+@[^@\s,\x00-\x1f]+\.[^@\s,\x00-\x1f]+", email):
                    raise ValueError("invalid email")
                provider = value.get("provider", "gmail")
                account_id = value.get("account_id", email)
                self._service(provider)
                self._identity(account_id)
                method = value["method"]
                if (not isinstance(method, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", method)
                        or (provider == "gmail" and method not in ("oauth", "app_password"))
                        or (provider == "gmail" and account_id != email)
                        or value["status"] not in ("ready", "needs_reconnect")
                        or not isinstance(value["credential_id"], str)
                        or not re.fullmatch(r"[a-f0-9]{32}", value["credential_id"])
                        or (provider, account_id) in seen):
                    raise ValueError("invalid account")
                seen.add((provider, account_id))
                accounts.append(Account(email, method, value["credential_id"], value["status"], provider, account_id))
            return accounts
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise AccountAuthError("Account configuration is invalid; restore accounts.json instead of resetting it.") from exc

    def accounts(self, provider: str | None = None) -> list[Account]:
        if provider is not None:
            self._service(provider)
        with profile_file_lock(self.root / "gmail-auth.lock"):
            accounts = self._load()
            return [account for account in accounts if provider is None or account.provider == provider]

    def _save(self, accounts: list[Account]) -> None:
        legacy = all(account.provider == "gmail" and account.account_id == account.email for account in accounts)
        records = []
        for account in accounts:
            record = {
                "email": account.email, "method": account.method,
                "credential_id": account.credential_id, "status": account.status,
            }
            if not legacy:
                record.update(provider=account.provider, account_id=account.account_id)
            records.append(record)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.root, delete=False) as output:
                temporary = Path(output.name)
                json.dump({"v": 1 if legacy else 2, "accounts": records}, output)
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
        identity = (account.provider, account.account_id)
        self._save([
            account if (item.provider, item.account_id) == identity else item for item in accounts
        ] if any((item.provider, item.account_id) == identity for item in accounts) else [*accounts, account])

    def activate(self, adapter: CredentialAdapter[T], account_id: str, email: str, method: str, secret: str) -> None:
        """Publish a caller-tested candidate without disturbing the previous credential."""
        try:
            self._service(adapter.provider)
            self._identity(account_id)
            if isinstance(email, str):
                email = email.strip().casefold()
            if not isinstance(email, str) or not re.fullmatch(
                r"[^@\s,\x00-\x1f]+@[^@\s,\x00-\x1f]+\.[^@\s,\x00-\x1f]+", email
            ) or not isinstance(method, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", method) or not secret:
                raise ValueError("invalid candidate")
            if adapter.provider == "gmail" and method not in ("oauth", "app_password"):
                raise ValueError("invalid Gmail method")
            if adapter.provider == "gmail" and account_id != email:
                raise ValueError("invalid Gmail identity")
            serialized = adapter.to_serialized(method, adapter.from_serialized(method, secret))
            if not isinstance(serialized, str) or not serialized:
                raise ValueError("empty credential")
        except (ValueError, KeyError, TypeError) as exc:
            raise AccountAuthError("A tested connection and valid credential are required.") from exc
        with self._account_lock(adapter.provider, account_id), profile_file_lock(self.root / "gmail-auth.lock"):
            previous = next((item for item in self._load()
                             if (item.provider, item.account_id) == (adapter.provider, account_id)), None)
            account = Account(email, method, uuid.uuid4().hex, provider=adapter.provider, account_id=account_id)
            service = self._service(adapter.provider)
            try:
                keyring = self._keyring()
                keyring.set_password(service, self._key(account.credential_id), serialized)
                try:
                    self._replace(account)
                except (OSError, AccountAuthError):
                    try:
                        keyring.delete_password(service, self._key(account.credential_id))
                    except (KeyringError, OSError, RuntimeError):
                        logger.warning("A staged protected credential could not be removed after a failed switch.")
                    raise
                adapter.forget(account_id)
                if previous is not None:
                    try:
                        keyring.delete_password(service, self._key(previous.credential_id))
                    except (KeyringError, OSError, RuntimeError):
                        logger.warning("Connection switched, but an obsolete protected credential could not be removed.")
            except (KeyringError, OSError, RuntimeError) as exc:
                raise AccountAuthError("Could not save the tested connection in protected storage.") from exc

    def login(self, adapter: CredentialAdapter[T], account_id: str) -> tuple[Account, str]:
        with self._account_lock(adapter.provider, account_id):
            account = next((item for item in self.accounts(adapter.provider) if item.account_id == account_id), None)
            if account is None:
                raise AccountAuthError("This account is not configured.")
            if account.status == "needs_reconnect":
                raise ReconnectRequired(adapter.reconnect_message)
            try:
                keyring = self._keyring()
                service = self._service(adapter.provider)
                key = self._key(account.credential_id)
                raw = keyring.get_password(service, key)
                if not raw:
                    raise ReconnectRequired("Credentials are missing. " + adapter.reconnect_message)
                credential = adapter.from_serialized(account.method, raw)
                try:
                    resolved = adapter.resolve(account, credential)
                except AuthorizationRevoked:
                    with profile_file_lock(self.root / "gmail-auth.lock"):
                        self._replace(replace(account, status="needs_reconnect"))
                    raise
                if resolved.changed:
                    keyring.set_password(service, key, adapter.to_serialized(account.method, resolved.credential))
                adapter.remember(account, resolved.credential)
                return account, resolved.value
            except AccountAuthError:
                raise
            except (KeyringError, OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
                raise AccountAuthError("Credentials could not be read, refreshed or saved; unlock or restore protected storage.") from exc

    def forget_access_token(self, adapter: CredentialAdapter[T], account_id: str, credential_id: str) -> None:
        with self._account_lock(adapter.provider, account_id):
            adapter.forget(account_id, credential_id)

    def credential_entries(self, provider: str | None = None) -> list[tuple[str, str]]:
        return [(self._service(account.provider), self._key(account.credential_id))
                for account in self.accounts(provider)]
