from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from utils import profile_lifecycle as lifecycle
from utils import secrets_vault, trial_state, trial_usage
from gmail.account_auth import AccountAuthStore
from gmail import account_auth


@pytest.fixture
def profile(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    root = home / "profile"
    lifecycle.register_profile(root)
    values = {}
    backend = SimpleNamespace(
        get_password=lambda service, name: values.get((service, name)),
        set_password=lambda service, name, value: values.__setitem__((service, name), value),
        delete_password=lambda service, name: values.pop((service, name)),
    )
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(root))
    monkeypatch.setattr(secrets_vault, "protected_keyring", lambda: backend)
    monkeypatch.setattr(account_auth, "protected_keyring", lambda: backend)
    monkeypatch.setattr(trial_usage, "_keyring", lambda: backend)
    yield root, values, backend
    lifecycle.release_profile(root)


def test_cancel_is_read_only_and_does_not_unlock_vault(profile, monkeypatch):
    print("TEST: Cancel destructive confirmation.")
    print("EXPECTED: Profile bytes and protected credentials unchanged; no vault unlock.")
    root, values, _ = profile
    (root / "memory.db").write_bytes(b"learning")
    before = {item.name: item.read_bytes() for item in root.iterdir()}
    prepare = Mock(side_effect=AssertionError("vault opened"))
    monkeypatch.setattr(secrets_vault, "prepare_profile_secret_removal", prepare)
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    assert not lifecycle.confirm_full_wipe(root)
    assert {item.name: item.read_bytes() for item in root.iterdir()} == before
    assert not values
    prepare.assert_not_called()
    print("RESULT: Cancellation changed nothing.")


def test_confirmed_wipe_preserves_device_trial(profile, tmp_path, monkeypatch):
    print("TEST: Confirm full wipe on a disposable profile.")
    print("EXPECTED: Owned data is removed, while the device trial and unrelated credentials remain.")
    root, values, _ = profile
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(trial_state, "_utc_now", lambda: now)
    original = trial_state.local_trial()
    trial_state.free_usage()
    store = AccountAuthStore(root)
    store.activate("user@example.com", "app_password", "synthetic-password")
    keys = [*trial_state.profile_storage_entries(root), *store.credential_entries()]
    values[("unrelated", "entry")] = "keep"
    values[(secrets_vault.SERVICE_NAME, secrets_vault.VAULT_ENTRY)] = '{"GMAIL_EMAIL":"legacy@example.com"}'
    outside = tmp_path / "outside.txt"
    outside.write_text("keep")
    (root / "learning").mkdir()
    (root / "learning" / "memory.db").write_bytes(b"disposable learning")
    (root / "external-link").symlink_to(outside)
    lifecycle.full_wipe(root, f"DELETE {root}")
    assert not root.exists()
    assert all(key not in values for key in keys)
    assert len(values) == 3 and outside.read_text() == "keep"
    lifecycle.register_profile(root)
    now += timedelta(days=40)
    fresh = trial_state.local_trial()
    assert not fresh.active and fresh.first_run_utc == original.first_run_utc
    print("RESULT: Owned data was removed without restarting the device trial.")


@pytest.mark.parametrize("kind", ["home", "workspace", "temp", "symlink", "unmarked", "copied-marker"])
def test_unsafe_targets_are_rejected_without_data_loss(profile, tmp_path, kind):
    root, _, _ = profile
    target = root
    if kind == "home":
        target = Path.home()
    elif kind == "workspace":
        target = Path(__file__).resolve().parents[1]
    elif kind == "temp":
        import tempfile
        target = Path(tempfile.gettempdir())
    elif kind == "symlink":
        target = tmp_path / "alias"
        target.symlink_to(root, target_is_directory=True)
    elif kind == "unmarked":
        target = tmp_path / "unmarked"
        target.mkdir()
        (target / "unrelated.txt").write_text("keep")
    elif kind == "copied-marker":
        target = tmp_path / "copied"
        target.mkdir()
        (target / lifecycle.MARKER).write_bytes((root / lifecycle.MARKER).read_bytes())
    with pytest.raises(lifecycle.ProfileError):
        lifecycle.full_wipe(target, f"DELETE {target.resolve()}")
    assert root.is_dir()
    if kind == "unmarked":
        assert (target / "unrelated.txt").read_text() == "keep"


def test_live_process_lease_prevents_wipe(profile):
    root, _, _ = profile
    code = (
        "import sys; from pathlib import Path; "
        "from utils.profile_lifecycle import ensure_profile_access; "
        "ensure_profile_access(Path(sys.argv[1])); print('ready', flush=True); sys.stdin.readline()"
    )
    process = subprocess.Popen(
        [sys.executable, "-c", code, str(root)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, cwd=Path(__file__).resolve().parents[1],
    )
    try:
        assert process.stdout.readline().strip() == "ready"
        with pytest.raises(lifecycle.ProfileError, match="Stop all"):
            lifecycle.full_wipe(root, f"DELETE {root}")
        assert root.exists()
    finally:
        process.communicate("\n", timeout=10)
    lifecycle.full_wipe(root, f"DELETE {root}")
    assert not root.exists()


def test_failed_wipe_blocks_startup_and_can_be_retried(profile, monkeypatch):
    root, _, backend = profile
    trial_state.local_trial()
    AccountAuthStore(root).activate("user@example.com", "app_password", "synthetic-password")
    original = backend.delete_password
    monkeypatch.setattr(backend, "delete_password", Mock(side_effect=RuntimeError("synthetic-vault-failure")))
    with pytest.raises(lifecycle.ProfileError, match="incomplete"):
        lifecycle.full_wipe(root, f"DELETE {root}")
    assert json.loads((root / lifecycle.MARKER).read_text())["state"] == "wiping"
    with pytest.raises(lifecycle.ProfileError, match="incomplete"):
        lifecycle.ensure_profile_access(root)
    monkeypatch.setattr(backend, "delete_password", original)
    lifecycle.full_wipe(root, f"DELETE {root}")
    assert not root.exists()


def test_upgrades_preserve_marker_learning_and_trial(profile):
    root, _, _ = profile
    (root / "memory.db").write_bytes(b"learning")
    trial_state.local_trial()
    from utils.license import current_device_id
    trial_file = trial_state._trial_dir() / f"{current_device_id()}.json"
    trial_before = trial_file.read_bytes()
    before = {name: (root / name).read_bytes() for name in (lifecycle.MARKER, "memory.db")}
    lifecycle.ensure_profile_access(root)
    lifecycle.ensure_profile_access(root)
    assert {name: (root / name).read_bytes() for name in before} == before
    assert trial_file.read_bytes() == trial_before


def test_unmarked_nonempty_profile_is_never_silently_adopted(tmp_path):
    (tmp_path / "unrelated.txt").write_text("keep")
    lifecycle.register_profile(tmp_path)
    assert not (tmp_path / lifecycle.MARKER).exists()


def test_wipe_cli_never_runs_normal_startup(profile, monkeypatch):
    import release_main
    root, _, _ = profile
    monkeypatch.setattr(sys, "argv", ["mailtiday", "--full-wipe", str(root)])
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    configure = Mock(side_effect=AssertionError("normal startup ran"))
    monkeypatch.setattr(release_main, "configure_runtime", configure)
    release_main.main()
    configure.assert_not_called()
    assert root.exists()


def test_service_import_does_not_write_profile_before_lease(profile, tmp_path):
    root, _, _ = profile
    before = sorted(str(path.relative_to(root)) for path in root.rglob("*"))
    environment = dict(os.environ, GMAIL_AGENT_CONFIG_FILE=str(tmp_path / "missing.env"))
    subprocess.run(
        [sys.executable, "-c", "import service.core"], env=environment,
        cwd=Path(__file__).resolve().parents[1], capture_output=True, check=True, timeout=15,
    )
    assert sorted(str(path.relative_to(root)) for path in root.rglob("*")) == before
