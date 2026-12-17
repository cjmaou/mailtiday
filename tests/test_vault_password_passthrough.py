from __future__ import annotations

import io
import sys

from utils import secrets_vault as sv


def test_password_comes_from_parent_env(monkeypatch):
    monkeypatch.setenv(sv.KEYRING_PASSWORD_ENV, "s3cret")
    assert sv._obtain_password() == "s3cret"


def test_no_terminal_never_prompts(monkeypatch):
    monkeypatch.delenv(sv.KEYRING_PASSWORD_ENV, raising=False)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))  # not a tty, like the MCP child
    monkeypatch.setattr("getpass.getpass", lambda *a, **k: (_ for _ in ()).throw(AssertionError("prompted")))
    assert sv._obtain_password() is None


def test_encrypted_vault_operations_are_serialized_across_accounts(monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace
    import time

    print("TEST: Concurrent Gmail/trial writes to a file-backed encrypted user vault.")
    print("EXPECTED: Whole-file keyring updates never overlap, even for different entries.")
    backend_type = type("EncryptedKeyring", (), {"__module__": "keyrings.alt.file"})
    backend = backend_type()
    backend.keyring_key = "synthetic-test-unlock"
    backend.file_path = str(tmp_path / "test-vault.cfg")
    active, maximum = 0, 0

    def write(*args):
        nonlocal active, maximum
        active += 1
        maximum = max(maximum, active)
        time.sleep(0.01)
        active -= 1

    monkeypatch.setattr(sv, "_KEYRING_AVAILABLE", True)
    monkeypatch.setattr(sv, "_ensure_usable_backend", lambda: True)
    monkeypatch.setattr(sv, "keyring", SimpleNamespace(get_keyring=lambda: backend, set_password=write))
    protected = sv.protected_keyring()
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(lambda index: protected.set_password("test-service", str(index), "synthetic"), range(8)))
    assert maximum == 1
    print("RESULT: PASS - shared protected-vault locking prevents concurrent whole-file rewrites.")
