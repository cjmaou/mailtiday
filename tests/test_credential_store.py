from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import multiprocessing
from pathlib import Path
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from gmail import account_auth
from utils import credential_store, secrets_vault
from utils.credential_store import (
    AccountAuthError, AuthorizationRevoked, CredentialStore, ReconnectRequired,
    ResolvedCredential, TemporaryAuthError,
)


class ExampleAdapter:
    provider = "example"
    reconnect_message = "Reconnect the example account."

    def __init__(self):
        self.failures = {}

    def from_serialized(self, method, secret):
        return json.loads(secret)

    def to_serialized(self, method, credential):
        return json.dumps(credential)

    def resolve(self, account, credential):
        if account.account_id in self.failures:
            raise self.failures[account.account_id]
        credential["generation"] += 1
        return ResolvedCredential(credential["secret"], credential, changed=True)

    def remember(self, account, credential):
        pass

    def forget(self, account_id, credential_id=None):
        pass


class FileBackend:
    def __init__(self, root):
        self.root = Path(root)

    def _path(self, service, name):
        return self.root / hashlib.sha256((service + ":" + name).encode()).hexdigest()

    def get_password(self, service, name):
        path = self._path(service, name)
        return path.read_text() if path.exists() else None

    def set_password(self, service, name, value):
        self._path(service, name).write_text(value)

    def delete_password(self, service, name):
        self._path(service, name).unlink()


def _process_refresh(root, keyring_root, ready, entered, release, result):
    class BlockingAdapter(ExampleAdapter):
        def resolve(self, account, credential):
            entered.set()
            if not release.wait(10):
                raise TimeoutError("test did not release refresh")
            return super().resolve(account, credential)

    backend = FileBackend(keyring_root)
    store = CredentialStore(Path(root), keyring_provider=lambda: backend)
    try:
        ready.set()
        result.put(("ok", store.login(BlockingAdapter(), "stable-id")[1]))
    except Exception as exc:
        result.put(("error", str(exc)))


@pytest.fixture
def stores(tmp_path, monkeypatch):
    values = {}
    backend = SimpleNamespace(
        get_password=lambda service, name: values.get((service, name)),
        set_password=lambda service, name, value: values.__setitem__((service, name), value),
        delete_password=lambda service, name: values.pop((service, name)),
    )
    monkeypatch.setattr(account_auth, "protected_keyring", lambda: backend)
    monkeypatch.setattr(account_auth, "_credentials", {})
    monkeypatch.setattr(secrets_vault, "protected_keyring", lambda: backend)
    return (
        account_auth.AccountAuthStore(tmp_path),
        CredentialStore(tmp_path, keyring_provider=lambda: backend),
        ExampleAdapter(), backend, values,
    )


def test_legacy_gmail_migrates_atomically_without_changing_protected_keys(stores):
    gmail, store, example, _, values = stores
    revision = "a" * 32
    legacy = {"v": 1, "accounts": [{
        "email": "Person@Example.com", "method": "app_password",
        "credential_id": revision, "status": "ready",
    }]}
    gmail.path.write_text(json.dumps(legacy))
    legacy_key = (account_auth.SERVICE, hashlib.sha256(str(gmail.root).encode()).hexdigest() + ":" + revision)
    values[legacy_key] = "existing-gmail-secret"
    assert gmail.login("person@example.com")[1] == "existing-gmail-secret"
    assert json.loads(gmail.path.read_text()) == legacy

    store.activate(example, "stable-id", "person@example.com", "oauth", '{"secret":"other-secret","generation":0}')
    assert json.loads(gmail.path.read_text())["v"] == 2
    assert gmail.login("person@example.com")[1] == "existing-gmail-secret"
    assert store.login(example, "stable-id")[1] == "other-secret"
    assert values[legacy_key] == "existing-gmail-secret"
    assert len(gmail.accounts()) == 1
    assert len(store.accounts()) == 2
    assert "secret" not in gmail.path.read_text()


def test_failed_schema_upgrade_preserves_legacy_metadata_and_key(stores, monkeypatch):
    gmail, store, example, _, values = stores
    gmail.activate("person@example.com", "app_password", "old-secret")
    before = gmail.path.read_bytes(), dict(values)
    monkeypatch.setattr(credential_store.os, "replace", Mock(side_effect=OSError("disk failure")))
    with pytest.raises(AccountAuthError, match="Could not save"):
        store.activate(example, "stable-id", "person@example.com", "oauth", '{"secret":"new","generation":0}')
    assert (gmail.path.read_bytes(), values) == before
    assert gmail.login("person@example.com")[1] == "old-secret"


def test_provider_identity_and_reconnect_are_isolated(stores):
    gmail, store, example, _, values = stores
    gmail.activate("person@example.com", "app_password", "gmail-secret")
    for identity in ("stable-id-1", "stable-id-2"):
        store.activate(example, identity, "person@example.com", "oauth", '{"secret":"example-secret","generation":0}')
    before = dict(values)
    example.failures["stable-id-1"] = AuthorizationRevoked("revoked")
    example.failures["stable-id-2"] = TemporaryAuthError("try again")
    with pytest.raises(ReconnectRequired):
        store.login(example, "stable-id-1")
    with pytest.raises(TemporaryAuthError):
        store.login(example, "stable-id-2")
    assert values == before
    assert {(item.provider, item.account_id): item.status for item in store.accounts()} == {
        ("gmail", "person@example.com"): "ready",
        ("example", "stable-id-1"): "needs_reconnect",
        ("example", "stable-id-2"): "ready",
    }
    assert gmail.login("person@example.com")[1] == "gmail-secret"
    del example.failures["stable-id-2"]
    assert store.login(example, "stable-id-2")[1] == "example-secret"
    assert any('"generation": 1' in value for value in values.values())


def test_other_provider_is_not_blocked_by_slow_refresh(stores):
    gmail, store, example, _, _ = stores
    gmail.activate("person@example.com", "app_password", "gmail-secret")
    store.activate(example, "stable-id", "person@example.com", "oauth", '{"secret":"other","generation":0}')
    started, release = threading.Event(), threading.Event()
    resolve = example.resolve

    def slow_resolve(account, credential):
        started.set()
        assert release.wait(5)
        return resolve(account, credential)

    example.resolve = slow_resolve
    with ThreadPoolExecutor(max_workers=2) as executor:
        future = executor.submit(store.login, example, "stable-id")
        try:
            assert started.wait(5)
            assert executor.submit(gmail.login, "person@example.com").result(timeout=2)[1] == "gmail-secret"
        finally:
            release.set()
        assert future.result(timeout=5)[1] == "other"


def test_same_identity_refreshes_are_serialized_across_store_instances(stores):
    gmail, store, example, backend, values = stores
    store.activate(example, "stable-id", "person@example.com", "oauth", '{"secret":"other","generation":0}')
    second_store = CredentialStore(gmail.root, keyring_provider=lambda: backend)
    entered, release, second_entered = threading.Event(), threading.Event(), threading.Event()
    resolve = example.resolve

    def coordinated_resolve(account, credential):
        if credential["generation"] == 0:
            entered.set()
            assert release.wait(5)
        else:
            second_entered.set()
        return resolve(account, credential)

    example.resolve = coordinated_resolve
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(store.login, example, "stable-id")
        try:
            assert entered.wait(5)
            second = executor.submit(second_store.login, example, "stable-id")
            assert not second_entered.wait(0.1)
        finally:
            release.set()
        assert first.result(timeout=5)[1] == second.result(timeout=5)[1] == "other"
    assert second_entered.is_set()
    assert json.loads(next(iter(values.values())))["generation"] == 2


def test_same_identity_refreshes_are_serialized_across_processes(tmp_path):
    keyring_root = tmp_path / "keyring"
    keyring_root.mkdir()
    backend = FileBackend(keyring_root)
    store = CredentialStore(tmp_path, keyring_provider=lambda: backend)
    store.activate(ExampleAdapter(), "stable-id", "person@example.com", "oauth", '{"secret":"other","generation":0}')
    context = multiprocessing.get_context("spawn")
    first_ready, second_ready = context.Event(), context.Event()
    first_entered, second_entered, release = context.Event(), context.Event(), context.Event()
    result = context.Queue()
    first = context.Process(target=_process_refresh, args=(tmp_path, keyring_root, first_ready, first_entered, release, result))
    second = context.Process(target=_process_refresh, args=(tmp_path, keyring_root, second_ready, second_entered, release, result))
    first.start()
    try:
        assert first_entered.wait(10)
        second.start()
        assert second_ready.wait(10)
        assert not second_entered.wait(0.5)
        release.set()
        first.join(10)
        second.join(10)
        assert first.exitcode == second.exitcode == 0
        assert [result.get(timeout=5) for _ in range(2)] == [("ok", "other"), ("ok", "other")]
        assert second_entered.is_set()
        service, key = store.credential_entries()[0]
        assert json.loads(backend.get_password(service, key))["generation"] == 2
    finally:
        release.set()
        for process in (first, second):
            if process.is_alive():
                process.terminate()
                process.join(5)
        result.close()


def test_wipe_enumerates_all_provider_credentials_but_not_shared_entries(stores):
    gmail, store, example, _, values = stores
    gmail.activate("person@example.com", "app_password", "gmail-secret")
    store.activate(example, "stable-id", "person@example.com", "oauth", '{"secret":"other","generation":0}')
    entries = store.credential_entries()
    values[("unrelated", "entry")] = "keep"
    values[(secrets_vault.SERVICE_NAME, secrets_vault.VAULT_ENTRY)] = "shared-legacy"
    remove = secrets_vault.prepare_profile_secret_removal(gmail.root)
    remove()
    assert all(entry not in values for entry in entries)
    assert values[("unrelated", "entry")] == "keep"
    assert values[(secrets_vault.SERVICE_NAME, secrets_vault.VAULT_ENTRY)] == "shared-legacy"
