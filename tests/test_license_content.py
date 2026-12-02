import json
import sys
from datetime import date, timedelta

import pytest
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import release_main
import utils.content_key as content_key
import utils.resource_bundle as bundles
from scripts import build_resource_bundle as builder
from utils.license import LicenseError, b64e


def signed_token(signing_key, license_id):
    payload = json.dumps({
        "v": 1, "lic": license_id, "email": "buyer@example.test",
        "edition": "pro", "updates_until": "2099-12-31",
    }, sort_keys=True, separators=(",", ":")).encode()
    return f"{b64e(payload)}.{b64e(signing_key.sign(payload))}"


@pytest.fixture
def issuance(monkeypatch, tmp_path):
    signing_key = Ed25519PrivateKey.generate()
    public_key = signing_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw,
    ).hex()
    source_key = Fernet.generate_key()
    source = tmp_path / "source"
    source.mkdir()
    for name in bundles.RESOURCE_NAMES:
        (source / name).write_bytes(Fernet(source_key).encrypt(f"contents of {name}".encode()))
    monkeypatch.setattr(builder, "load_private_key", lambda _: signing_key)
    monkeypatch.setattr(builder, "_public_key_hex", lambda: public_key)
    monkeypatch.setattr(builder, "resource_key", lambda: source_key)
    monkeypatch.setattr(bundles, "_public_key_hex", lambda: public_key)
    monkeypatch.setattr(content_key, "_public_key_hex", lambda: public_key)
    return signing_key, source_key, source


def test_personalized_bundle_requires_matching_signed_license_and_backs_up(issuance, monkeypatch, tmp_path):
    signing_key, source_key, source = issuance
    token = signed_token(signing_key, "first")
    other_token = signed_token(signing_key, "second")
    license_path = tmp_path / "license.lic"
    license_path.write_text(token, encoding="utf-8")
    bundle = tmp_path / "personal.bundle"
    builder.main(["--source-dir", str(source), "--output", str(bundle),
                  "--license-file", str(license_path), "--version", "1"])

    data = tmp_path / "data"
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(data))
    monkeypatch.setenv("GMAIL_LICENSE_FILE", str(license_path))
    config = data / "config"
    config.mkdir(parents=True)
    (config / "categories.enc").write_bytes(b"old customer data")
    license_path.write_text(other_token, encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["mailtiday", "--install-resource-bundle", str(bundle)])
    with pytest.raises(ValueError, match="does not match"):
        release_main.main()
    assert (config / "categories.enc").read_bytes() == b"old customer data"
    assert not (data / "resource-backups").exists()

    license_path.write_text(token, encoding="utf-8")
    release_main.main()
    release_main.validate_release_resources(data)
    encrypted = (config / "categories.enc").read_bytes()
    assert Fernet(content_key.current_content_key()).decrypt(encrypted) == b"contents of categories.enc"
    with pytest.raises(InvalidToken):
        Fernet(source_key).decrypt(encrypted)
    assert next((data / "resource-backups").glob("*/categories.enc")).read_bytes() == b"old customer data"

    license_path.write_text(other_token, encoding="utf-8")
    with pytest.raises(RuntimeError, match="does not match"):
        release_main.validate_release_resources(data)
    renewed_bundle = tmp_path / "renewed.bundle"
    builder.main(["--source-dir", str(source), "--output", str(renewed_bundle),
                  "--license-file", str(license_path), "--version", "2"])
    monkeypatch.setattr(sys, "argv", ["mailtiday", "--install-resource-bundle", str(renewed_bundle)])
    release_main.main()
    release_main.validate_release_resources(data)
    assert any(path.read_bytes() == encrypted
               for path in (data / "resource-backups").glob("*/categories.enc"))


def test_forged_license_cannot_derive_key_even_if_boolean_gate_is_patched(issuance, monkeypatch):
    signing_key, _, _ = issuance
    token = signed_token(signing_key, "first")
    forged = signed_token(Ed25519PrivateKey.generate(), "first")
    key = content_key.license_content_key(token)
    monkeypatch.setattr(content_key, "evaluate_token", lambda *args, **kwargs: type(
        "PatchedLicense", (), {"licensed": True, "trial_valid": False}
    )())
    with pytest.raises(LicenseError, match="signature"):
        content_key.license_content_key(forged)
    assert Fernet(key).decrypt(Fernet(key).encrypt(b"test")) == b"test"


def test_personalization_fails_for_wrong_source_key_without_creating_bundle(issuance, tmp_path):
    signing_key, _, source = issuance
    output = tmp_path / "broken.bundle"
    with pytest.raises(ValueError, match="Source key cannot decrypt"):
        bundles.build_resource_bundle(source, output, "1", signing_key,
                                      source_key=Fernet.generate_key(), content_key=Fernet.generate_key())
    assert not output.exists()


def test_compiled_resource_key_does_not_fall_back_to_vault(monkeypatch, tmp_path):
    monkeypatch.setenv("GMAIL_AGENT_COMPILED", "1")
    monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("GMAIL_LICENSE_FILE", str(tmp_path / "missing.lic"))
    with pytest.raises(LicenseError, match="Cannot read license"):
        content_key.resource_key()


def test_relative_license_path_survives_runtime_directory_change(issuance, monkeypatch, tmp_path):
    signing_key, _, _ = issuance
    (tmp_path / "license.lic").write_text(signed_token(signing_key, "first"), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GMAIL_LICENSE_FILE", "license.lic")
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path / "user"))
    data = release_main.configure_runtime()
    monkeypatch.chdir(data)
    assert content_key.current_content_key()


def test_partial_bundle_is_rejected_without_replacing_files(issuance, tmp_path):
    signing_key, source_key, source = issuance
    key = content_key.license_content_key(signed_token(signing_key, "first"))
    bundle = tmp_path / "partial.bundle"
    bundles.build_resource_bundle(source, bundle, "1", signing_key, ["categories.enc"],
                                  source_key=source_key, content_key=key)
    target = tmp_path / "config"
    target.mkdir()
    (target / "categories.enc").write_bytes(b"existing")
    with pytest.raises(ValueError, match="complete personalized"):
        bundles.install_resource_bundle(bundle, target, content_key=key, require_complete=True)
    assert (target / "categories.enc").read_bytes() == b"existing"


def test_compiled_resource_loaders_use_license_key_not_vault(issuance, monkeypatch, tmp_path):
    from gmail.category_config import CategoryConfig
    from gmail.prompt_manager import PromptManager, _resolve_encryption_key
    from gmail.prompt_secure import PromptSecure

    signing_key, source_key, source = issuance
    token = signed_token(signing_key, "first")
    license_path = tmp_path / "license.lic"
    license_path.write_text(token, encoding="utf-8")
    monkeypatch.setenv("GMAIL_LICENSE_FILE", str(license_path))
    monkeypatch.setenv("GMAIL_AGENT_COMPILED", "1")
    monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode())

    policy = b"categories:\n  OTHER:\n    default_action: KEEP\n    requires_action: true\n    is_purchase: false\n"
    (source / "categories.enc").write_bytes(Fernet(source_key).encrypt(policy))
    (source / "fallback.enc").write_bytes(Fernet(source_key).encrypt(b"Use this prompt"))
    (source / "lookup.enc").write_bytes(Fernet(source_key).encrypt(b"{}"))
    for name in bundles.RESOURCE_NAMES[:7]:
        (source / name).write_bytes(Fernet(source_key).encrypt(b'{"name": "bank"}'))
    bundle = tmp_path / "resources.bundle"
    bundles.build_resource_bundle(source, bundle, "1", signing_key,
                                  source_key=source_key, content_key=content_key.current_content_key())
    target = tmp_path / "user" / "config"
    bundles.install_resource_bundle(bundle, target, content_key=content_key.current_content_key(),
                                    require_complete=True)
    assert CategoryConfig(str(target)).get_default_action("OTHER") == "KEEP"
    assert PromptManager(str(target), _resolve_encryption_key())._fallback_prompt == "Use this prompt"
    assert PromptSecure(str(target)).get_prompt() == "Use this prompt"


def test_expired_trial_is_issuable_but_not_usable_at_runtime(issuance, monkeypatch):
    signing_key, _, _ = issuance
    today = date.today()
    payload = json.dumps({
        "v": 1, "lic": "T-123", "email": "buyer@example.test", "edition": "trial",
        "device_id": "DEV-TEST", "trial_start": (today - timedelta(days=31)).isoformat(),
        "trial_until": (today - timedelta(days=1)).isoformat(), "daily_limit": 50,
    }, sort_keys=True, separators=(",", ":")).encode()
    token = f"{b64e(payload)}.{b64e(signing_key.sign(payload))}"
    assert content_key.license_content_key(token, seller=True)
    monkeypatch.setattr("utils.license.current_device_id", lambda: "DEV-TEST")
    with pytest.raises(LicenseError, match="valid period"):
        content_key.license_content_key(token)
