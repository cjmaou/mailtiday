import json
from datetime import date
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from utils import license as licensing
from scripts import license_tool


def test_macos_device_id_ignores_changing_registry_properties(monkeypatch):
    monkeypatch.setattr(licensing.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(licensing.platform, "node", lambda: "original-host")
    monkeypatch.setattr(licensing.platform, "machine", lambda: "arm64")
    uuid = "01234567-89AB-CDEF-0123-456789ABCDEF"
    outputs = iter([
        f'"IOPlatformUUID" = "{uuid}"\n"IOBusyInterest" = 1',
        f'"IOPlatformUUID" = "{uuid}"\n"IOBusyInterest" = 2',
    ])
    monkeypatch.setattr(licensing.subprocess, "check_output", lambda *args, **kwargs: next(outputs))
    first = licensing.current_device_id()
    monkeypatch.setattr(licensing.platform, "node", lambda: "renamed-host")
    monkeypatch.setattr(licensing.platform, "machine", lambda: "x86_64")
    assert licensing.current_device_id() == first


def test_macos_license_accepts_current_and_matching_legacy_device_ids(monkeypatch):
    monkeypatch.setattr(licensing.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(licensing.platform, "node", lambda: "my-mac")
    monkeypatch.setattr(licensing.platform, "machine", lambda: "arm64")
    output = '"IOPlatformUUID" = "01234567-89AB-CDEF-0123-456789ABCDEF"\n"dynamic" = 1'
    monkeypatch.setattr(licensing.subprocess, "check_output", lambda *args, **kwargs: output)
    stable_id = licensing.current_device_id()
    legacy_id = licensing._device_hash(["Darwin", "my-mac", "arm64", output])
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw,
    ).hex()

    def validate(device_id):
        payload = json.dumps({
            "v": 1, "lic": "example", "email": "customer@example.com",
            "edition": "pro", "updates_until": "2027-12-31", "device_id": device_id,
        }).encode()
        token = licensing.b64e(payload) + "." + licensing.b64e(private_key.sign(payload))
        return licensing.evaluate_token(token, public_key_hex=public_key, build_date=date(2026, 11, 28))

    assert validate(stable_id).licensed
    assert validate(legacy_id).licensed
    assert not validate("DEV-00000000000000000000").licensed


def test_macos_trial_remains_bound_when_other_registry_properties_change(monkeypatch):
    monkeypatch.setattr(licensing.platform, "system", lambda: "Darwin")
    outputs = iter([
        '"IOPlatformUUID" = "01234567-89AB-CDEF-0123-456789ABCDEF"\n"dynamic" = 1',
        '"IOPlatformUUID" = "01234567-89AB-CDEF-0123-456789ABCDEF"\n"dynamic" = 2',
    ])
    monkeypatch.setattr(licensing.subprocess, "check_output", lambda *args, **kwargs: next(outputs))
    device_id = licensing.current_device_id()
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw,
    ).hex()
    payload = json.dumps({
        "v": 1, "lic": "T-123", "email": "customer@example.com", "edition": "trial",
        "device_id": device_id, "trial_start": "2026-11-28",
        "trial_until": "2026-12-28", "daily_limit": 50,
    }).encode()
    token = licensing.b64e(payload) + "." + licensing.b64e(private_key.sign(payload))
    assert licensing.evaluate_token(token, public_key_hex=public_key).trial_valid


@pytest.mark.parametrize("output", [
    '"unrelated" = "value"',
    '"IOPlatformUUID" = "not-a-uuid"',
    '"IOPlatformUUID" = "00000000-0000-0000-0000-000000000000"',
])
def test_macos_missing_or_invalid_uuid_fails_closed(monkeypatch, output):
    monkeypatch.setattr(licensing.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(licensing.subprocess, "check_output", lambda *args, **kwargs: output)
    with pytest.raises(licensing.LicenseError, match="platform UUID"):
        licensing.current_device_id()


def test_trial_recovery_to_new_device_id_preserves_expiration(monkeypatch, tmp_path):
    private_key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(license_tool, "load_private_key", lambda directory: private_key)
    old_id = "DEV-" + "A" * 20
    new_id = "DEV-" + "B" * 20
    args = SimpleNamespace(
        email="customer@example.com", device_id=old_id, previous_device_id=None,
        start="2026-11-28", out=tmp_path / "old.lic", key_dir=tmp_path, recovery=False,
    )
    license_tool.cmd_issue_trial(args)
    args.device_id = new_id
    args.previous_device_id = old_id
    args.recovery = True
    args.start = None
    args.out = tmp_path / "recovered.lic"
    license_tool.cmd_issue_trial(args)
    public_key = private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw,
    ).hex()
    result = licensing.evaluate_token(
        licensing._read_token(args.out), public_key_hex=public_key, expected_device_id=new_id,
    )
    assert result.trial_valid
    assert result.trial_start == date(2026, 11, 28)
    assert result.trial_until == date(2026, 12, 28)
    assert result.trial_initial_used == 50


def test_trial_device_migration_rejects_conflicting_history(monkeypatch, tmp_path):
    private_key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(license_tool, "load_private_key", lambda directory: private_key)
    old_id = "DEV-" + "A" * 20
    new_id = "DEV-" + "B" * 20
    args = SimpleNamespace(
        email="customer@example.com", device_id=old_id, previous_device_id=None,
        start="2026-11-01", out=tmp_path / "old.lic", key_dir=tmp_path, recovery=False,
    )
    license_tool.cmd_issue_trial(args)
    args.device_id = new_id
    args.start = "2026-11-10"
    args.out = tmp_path / "new.lic"
    license_tool.cmd_issue_trial(args)
    args.previous_device_id = old_id
    args.recovery = True
    args.start = None
    args.out = tmp_path / "recovered.lic"
    with pytest.raises(SystemExit, match="different trial history"):
        license_tool.cmd_issue_trial(args)
