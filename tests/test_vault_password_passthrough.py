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


def test_corrupt_vault_is_not_overwritten_during_setup(monkeypatch, tmp_path):
    import pytest
    from types import SimpleNamespace
    from unittest.mock import Mock

    print("TEST: Edit a corrupt credential vault.")
    print("EXPECTED: An explicit failure before prompts/writes; existing entries are not replaced with an empty object.")
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path / "profile"))
    monkeypatch.setattr(sv, "_KEYRING_AVAILABLE", True)
    monkeypatch.setattr(sv, "_ensure_usable_backend", lambda: True)
    monkeypatch.setattr(sv, "_backend_name", lambda: "synthetic protected backend")
    monkeypatch.setattr(sv, "_cache", None)
    backend = SimpleNamespace(get_password=lambda *args: '["not", "a", "credential object"]', set_password=Mock())
    monkeypatch.setattr(sv, "protected_keyring", lambda: backend)
    with pytest.raises(sv.VaultError, match="corrupt"):
        sv.setup_vault()
    backend.set_password.assert_not_called()
    print("RESULT: Corrupt protected data was not overwritten.")


def test_setup_write_failure_is_not_reported_as_success(monkeypatch, tmp_path, capsys):
    import pytest
    from types import SimpleNamespace
    from unittest.mock import Mock

    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path / "profile"))
    monkeypatch.setattr(sv, "_KEYRING_AVAILABLE", True)
    monkeypatch.setattr(sv, "_ensure_usable_backend", lambda: True)
    monkeypatch.setattr(sv, "_backend_name", lambda: "synthetic protected backend")
    monkeypatch.setattr(sv, "_load_vault_blob", lambda **kwargs: {"GMAIL_EMAIL": "test@example.com"})
    backend = SimpleNamespace(set_password=Mock(side_effect=RuntimeError("must-not-print-secret")))
    monkeypatch.setattr(sv, "protected_keyring", lambda: backend)
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    monkeypatch.setattr("getpass.getpass", lambda prompt: "")
    with pytest.raises(sv.VaultError):
        sv.setup_vault()
    output = capsys.readouterr().out
    assert "Saved " not in output and "must-not-print-secret" not in output


def test_macos_selects_direct_keyring_backend(monkeypatch):
    """The macOS chainer must not be returned as the protected credential backend."""
    from types import SimpleNamespace

    monkeypatch.setattr(sv.sys, "platform", "darwin")
    from keyring.backends.macOS import Keyring as MacOSKeyring

    direct = MacOSKeyring()
    set_calls = []
    fake_keyring = SimpleNamespace(
        get_keyring=lambda: object(),
        set_keyring=lambda backend: set_calls.append(backend),
    )
    monkeypatch.setattr(sv, "keyring", fake_keyring)

    assert sv._select_macos_keyring()
    assert len(set_calls) == 1
    assert isinstance(set_calls[0], MacOSKeyring)
