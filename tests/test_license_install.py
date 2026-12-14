import json
import os
import stat
import subprocess
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import release_main
from utils import license as licensing


def _signed_trial(device_id: str) -> tuple[str, str]:
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw,
    ).hex()
    today = date.today()
    payload = json.dumps({
        "v": 1,
        "lic": "T-INSTALL-TEST",
        "email": "customer@example.test",
        "edition": "trial",
        "device_id": device_id,
        "major_versions": [1],
        "trial_start": today.isoformat(),
        "trial_until": (today + timedelta(days=30)).isoformat(),
        "daily_limit": 50,
    }, sort_keys=True, separators=(",", ":")).encode()
    token = f"{licensing.b64e(payload)}.{licensing.b64e(private_key.sign(payload))}"
    return token, public_key


def test_install_license_validates_and_copies_to_user_data_directory(
    monkeypatch, tmp_path,
):
    print("TEST: validate a signed trial license and install it in the user data directory")
    device_id = "DEV-1234567890ABCDEF1234"
    token, public_key = _signed_trial(device_id)
    monkeypatch.setattr(licensing, "_free_public_key_hex", lambda: public_key)
    monkeypatch.setattr(licensing, "current_device_id", lambda: device_id)
    monkeypatch.delenv("GMAIL_LICENSE_FILE", raising=False)

    source = tmp_path / "Downloads" / "license.lic"
    source.parent.mkdir()
    source.write_text(f"# Signed trial license\n{token}\n", encoding="utf-8")
    data_dir = tmp_path / "user-data"

    installed = release_main.install_license_file(source, data_dir)

    assert installed == data_dir / "license.lic"
    assert installed.read_text(encoding="utf-8").endswith(f"{token}\n")
    assert stat.S_IMODE(installed.stat().st_mode) == 0o600
    print(f"RESULT: PASS - signed license installed at {installed}")


def test_install_license_rejects_wrong_device_without_creating_destination(
    monkeypatch, tmp_path,
):
    print("TEST: reject a signed license bound to another device")
    token, public_key = _signed_trial("DEV-OTHERDEVICE12345678")
    monkeypatch.setattr(licensing, "_free_public_key_hex", lambda: public_key)
    monkeypatch.setattr(licensing, "current_device_id", lambda: "DEV-1234567890ABCDEF1234")
    monkeypatch.delenv("GMAIL_LICENSE_FILE", raising=False)
    source = tmp_path / "license.lic"
    source.write_text(token, encoding="utf-8")
    data_dir = tmp_path / "user-data"

    try:
        release_main.install_license_file(source, data_dir)
    except ValueError as exc:
        assert "device" in str(exc).lower()
    else:
        raise AssertionError("A license for another device must not be installed.")

    assert not (data_dir / "license.lic").exists()
    print("RESULT: PASS - mismatched license rejected; destination remains absent")


def test_setup_license_opens_request_draft_and_imports_received_file(
    monkeypatch, tmp_path, capsys,
):
    print("TEST: open a prefilled license-request email and import the received license")
    device_id = "DEV-1234567890ABCDEF1234"
    token, public_key = _signed_trial(device_id)
    monkeypatch.setattr(licensing, "_free_public_key_hex", lambda: public_key)
    monkeypatch.setattr(licensing, "current_device_id", lambda: device_id)
    monkeypatch.delenv("GMAIL_LICENSE_FILE", raising=False)
    monkeypatch.setenv("LICENSE_REQUEST_EMAIL", "trial-test@example.test")
    source = tmp_path / "Downloads" / "license.lic"
    source.parent.mkdir()
    source.write_text(token, encoding="utf-8")
    answers = iter(["customer@example.test", str(source)])
    opened_urls: list[str] = []

    def answer_prompt(prompt: str) -> str:
        assert prompt
        return next(answers)

    def open_email_draft(url: str) -> bool:
        opened_urls.append(url)
        return True

    monkeypatch.setattr("builtins.input", answer_prompt)
    monkeypatch.setattr(release_main.webbrowser, "open", open_email_draft)
    data_dir = tmp_path / "user-data"

    release_main.setup_license(data_dir)

    assert len(opened_urls) == 1
    parsed = urlparse(opened_urls[0])
    assert parsed.scheme == "mailto"
    assert parsed.path == "trial-test@example.test"
    body = parse_qs(parsed.query)["body"][0]
    assert "customer@example.test" in body
    assert device_id in body
    assert (data_dir / "license.lic").read_text(encoding="utf-8") == token
    output = capsys.readouterr().out
    assert "A license request draft was opened" in output
    assert "Installed license:" in output
    print(f"RESULT: PASS - request draft opened and license installed at {data_dir / 'license.lic'}")


def test_license_request_url_uses_mailto_percent_encoding(monkeypatch):
    monkeypatch.setenv("LICENSE_REQUEST_EMAIL", "trial-test@example.test")
    device_id = "DEV-1234567890ABCDEF1234"

    url = release_main.license_request_url("customer+trial@example.test", device_id)
    parsed = urlparse(url)
    fields = dict(part.split("=", 1) for part in parsed.query.split("&"))

    assert unquote(fields["subject"]) == "MailTiday license request"
    assert unquote(fields["body"]) == (
        "Please issue a MailTiday license for this installation.\n\n"
        "Customer email: customer+trial@example.test\n"
        f"Device ID: {device_id}\n"
    )
    assert "+" not in parsed.query


def test_setup_license_skips_request_when_valid_license_already_installed(
    monkeypatch, tmp_path, capsys,
):
    print("TEST: skip the request flow when a valid user license is already installed")
    device_id = "DEV-1234567890ABCDEF1234"
    token, public_key = _signed_trial(device_id)
    monkeypatch.setattr(licensing, "_free_public_key_hex", lambda: public_key)
    monkeypatch.setattr(licensing, "current_device_id", lambda: device_id)
    monkeypatch.delenv("GMAIL_LICENSE_FILE", raising=False)
    data_dir = tmp_path / "user-data"
    data_dir.mkdir()
    (data_dir / "license.lic").write_text(token, encoding="utf-8")

    def unexpected_email_draft(url: str) -> bool:
        raise AssertionError(f"Must not open a request draft: {url}")

    monkeypatch.setattr(release_main.webbrowser, "open", unexpected_email_draft)

    release_main.setup_license(data_dir)

    assert "A valid license is already installed" in capsys.readouterr().out
    print("RESULT: PASS - existing license detected; no request was opened")


def test_install_script_runs_license_setup_after_application_install(tmp_path):
    print("TEST: verify the platform installers run license setup after application install")
    core_dir = Path(__file__).resolve().parents[1]
    install_script = tmp_path / "setup.sh"
    install_script.write_text(
        (core_dir / "release" / "setup.sh").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    executable = tmp_path / "mailtiday"
    executable.write_text(
        "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$INSTALL_CALLS\"\n",
        encoding="utf-8",
    )
    executable.chmod(executable.stat().st_mode | stat.S_IXUSR)
    calls_file = tmp_path / "calls.txt"
    environment = {**os.environ, "INSTALL_CALLS": str(calls_file)}

    subprocess.run(
        ["sh", str(install_script)],
        check=True, capture_output=True, text=True, env=environment,
    )

    assert calls_file.read_text(encoding="utf-8").splitlines() == [
        "--smoke-test", "--install", "--setup-license",
    ]
    windows_script = (core_dir / "release" / "setup.cmd").read_text(encoding="utf-8")
    assert '"%~dp0mailtiday.exe" --setup-license' in windows_script
    print("RESULT: PASS - POSIX and Windows installers invoke --setup-license")
