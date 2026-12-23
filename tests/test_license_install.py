import json
import os
import stat
import subprocess
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import release_main
from utils import license as licensing


def _pro_token(*, device_id=None):
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
    payload = {"v": 1, "lic": "L-TEST", "email": "buyer@example.test", "edition": "pro",
               "updates_until": "2099-12-31", "major_versions": [1]}
    if device_id is not None:
        payload["device_id"] = device_id
    data = json.dumps(payload).encode()
    return f"{licensing.b64e(data)}.{licensing.b64e(key.sign(data))}", public


def test_install_portable_pro(monkeypatch, tmp_path):
    token, public = _pro_token()
    monkeypatch.setattr(licensing, "_public_key_hex", lambda: public)
    monkeypatch.delenv("GMAIL_LICENSE_FILE", raising=False)
    source = tmp_path / "download.lic"
    source.write_text(token)
    destination = release_main.install_license_file(source, tmp_path / "profile")
    assert destination.read_text() == token
    assert stat.S_IMODE(destination.stat().st_mode) == 0o600


def test_install_rejects_device_bound_pro(monkeypatch, tmp_path):
    token, public = _pro_token(device_id="DEV-TEST")
    monkeypatch.setattr(licensing, "_public_key_hex", lambda: public)
    source = tmp_path / "download.lic"
    source.write_text(token)
    with pytest.raises(ValueError, match="device ID"):
        release_main.install_license_file(source, tmp_path / "profile")
    assert not (tmp_path / "profile" / "pro.lic").exists()


def test_setup_does_not_start_trial_or_prompt(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(licensing, "load_license", lambda **kwargs: licensing._trial("not installed"))
    monkeypatch.setattr("builtins.input", lambda _: pytest.fail("unexpected prompt"))
    release_main.setup_license(tmp_path)
    output = capsys.readouterr().out
    assert "starts on first launch" in output
    assert "To start MailTiday later, run: mailtiday" in output
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("platform", "instruction"),
    [
        ("darwin", "run ./mailtiday from the extracted folder"),
        ("win32", r"run .\mailtiday.exe from the extracted folder"),
    ],
)
def test_setup_prints_platform_launch_command(monkeypatch, tmp_path, capsys, platform, instruction):
    monkeypatch.setattr(licensing, "load_license", lambda **kwargs: licensing._trial("not installed"))
    monkeypatch.setattr(release_main.sys, "platform", platform)
    release_main.setup_license(tmp_path)
    assert instruction in capsys.readouterr().out


def test_install_scripts_run_license_setup(tmp_path):
    root = Path(__file__).resolve().parents[1]
    script = tmp_path / "setup.sh"
    script.write_text((root / "release" / "setup.sh").read_text())
    exe = tmp_path / "mailtiday"
    exe.write_text("#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$INSTALL_CALLS\"\n")
    exe.chmod(0o700)
    calls = tmp_path / "calls"
    subprocess.run(["sh", str(script)], check=True, env={**os.environ, "INSTALL_CALLS": str(calls)})
    assert calls.read_text().splitlines() == ["--smoke-test", "--install", "--setup-license"]
    assert '"%~dp0mailtiday.exe" --setup-license' in (root / "release" / "setup.cmd").read_text()
