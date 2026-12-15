import json
import sys
from datetime import date, timedelta
from zipfile import ZipFile

import pytest
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import release_main
import utils.content_key as content_key
import utils.license as licensing
import utils.license_pubkey as license_pubkey
import utils.resource_bundle as bundles
from scripts import build_resource_bundle as builder
from utils.license import LicenseError, b64e


def signed_token(signing_key, license_id):
    payload = json.dumps({
        "v": 1, "lic": license_id, "email": "buyer@example.test",
        "edition": "pro", "updates_until": "2099-12-31",
    }, sort_keys=True, separators=(",", ":")).encode()
    return f"{b64e(payload)}.{b64e(signing_key.sign(payload))}"


def signed_trial_token(signing_key):
    today = date.today()
    payload = json.dumps({
        "v": 1, "lic": "T-123", "email": "buyer@example.test",
        "edition": "trial", "device_id": "DEV-123",
        "trial_start": (today - timedelta(days=1)).isoformat(),
        "trial_until": (today + timedelta(days=1)).isoformat(), "daily_limit": 50,
    }, sort_keys=True, separators=(",", ":")).encode()
    return f"{b64e(payload)}.{b64e(signing_key.sign(payload))}"


def test_license_keys_are_restricted_to_their_editions(monkeypatch):
    pro_key, old_pro_key, free_key, unknown_key = [Ed25519PrivateKey.generate() for _ in range(4)]
    public = lambda key: key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
    monkeypatch.setattr(licensing, "_public_key_hex", lambda: public(pro_key))
    monkeypatch.setattr(license_pubkey, "FREE_PUBLIC_KEY_HEX", public(free_key), raising=False)
    monkeypatch.setattr(license_pubkey, "LEGACY_PRO_PUBLIC_KEY_HEXES", (public(old_pro_key),))
    monkeypatch.setattr(licensing, "current_device_id", lambda: "DEV-123")

    assert licensing.evaluate_token(signed_token(pro_key, "pro")).licensed
    assert licensing.evaluate_token(signed_token(old_pro_key, "old-pro")).licensed
    assert licensing.evaluate_token(signed_trial_token(free_key)).trial_valid
    assert content_key.license_content_key(signed_token(pro_key, "pro"))
    assert content_key.license_content_key(signed_trial_token(free_key))

    for token in (signed_token(free_key, "forged-pro"), signed_trial_token(pro_key), signed_trial_token(old_pro_key),
                  signed_token(unknown_key, "unknown"), signed_trial_token(unknown_key)):
        result = licensing.evaluate_token(token)
        assert not result.licensed and not result.trial_valid
        with pytest.raises(LicenseError, match="signature"):
            content_key.license_content_key(token)

    assert not licensing.evaluate_token(signed_token(free_key, "forged-pro"), public_key_hex=public(free_key)).licensed
    assert not licensing.evaluate_token(signed_trial_token(pro_key), public_key_hex=public(pro_key)).trial_valid
    assert not licensing.evaluate_token(signed_trial_token(old_pro_key), public_key_hex=public(old_pro_key)).trial_valid
    legacy = json.dumps({"v": 1, "lic": "legacy", "email": "buyer@example.test",
                         "updates_until": "2099-12-31"}).encode()
    legacy_free = f"{b64e(legacy)}.{b64e(free_key.sign(legacy))}"
    assert not licensing.evaluate_token(legacy_free).licensed
    monkeypatch.setattr(license_pubkey, "FREE_PUBLIC_KEY_HEX", public(pro_key))
    assert not licensing.evaluate_token(signed_token(pro_key, "same-key")).licensed
    monkeypatch.setattr(license_pubkey, "FREE_PUBLIC_KEY_HEX", public(old_pro_key))
    assert not licensing.evaluate_token(signed_token(pro_key, "shared-legacy-key")).licensed


def test_pro_key_init_preserves_free_public_key(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from scripts import license_tool

    utils = tmp_path / "utils"
    utils.mkdir()
    public_key = utils / "license_pubkey.py"
    free_key = "12" * 32
    public_key.write_text(f'PUBLIC_KEY_HEX = "{"34" * 32}"\nFREE_PUBLIC_KEY_HEX = "{free_key}"\n')
    monkeypatch.setattr(license_tool, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(license_tool.getpass, "getpass", lambda _: "")
    license_tool.cmd_init(SimpleNamespace(key_dir=tmp_path / "keys"))
    assert f'FREE_PUBLIC_KEY_HEX = "{free_key}"' in public_key.read_text()
    assert f'LEGACY_PRO_PUBLIC_KEY_HEXES = ({repr("34" * 32)},)' in public_key.read_text()


def test_smoke_test_rejects_missing_or_shared_edition_keys(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(release_main, "configure_runtime", lambda **kwargs: tmp_path)
    monkeypatch.setattr(release_main.importlib, "import_module", lambda name: None)
    monkeypatch.setattr(sys, "argv", ["mailtiday", "--smoke-test"])
    monkeypatch.setattr(licensing, "_public_key_hex", lambda: "11" * 32)
    for free in ("", "11" * 32, "not-hex"):
        monkeypatch.setattr(licensing, "_free_public_key_hex", lambda: free)
        with pytest.raises(RuntimeError, match="Free and Pro"):
            release_main.main()
    monkeypatch.setattr(licensing, "_free_public_key_hex", lambda: "22" * 32)
    release_main.main()
    assert '"status": "ok"' in capsys.readouterr().out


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
    monkeypatch.setattr(licensing, "_public_key_hex", lambda: public_key)
    return signing_key, source_key, source


def test_personalized_bundle_requires_matching_signed_license_and_backs_up(issuance, monkeypatch, tmp_path):
    signing_key, source_key, source = issuance
    token = signed_token(signing_key, "first")
    other_token = signed_token(signing_key, "second")
    license_path = tmp_path / "license.lic"
    license_path.write_text(token, encoding="utf-8")
    bundle = tmp_path / "personal.bundle"
    bundles.build_resource_bundle(source, bundle, "1", signing_key, source_key=source_key,
                                  content_key=content_key.license_content_key(token, seller=True))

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
    bundles.build_resource_bundle(source, renewed_bundle, "2", signing_key, source_key=source_key,
                                  content_key=content_key.license_content_key(other_token, seller=True))
    monkeypatch.setattr(sys, "argv", ["mailtiday", "--install-resource-bundle", str(renewed_bundle)])
    release_main.main()
    release_main.validate_release_resources(data)
    assert any(path.read_bytes() == encrypted
               for path in (data / "resource-backups").glob("*/categories.enc"))


def test_free_bundle_works_for_pro_trial_and_renewal(issuance, monkeypatch, tmp_path):
    from gmail.category_config import CategoryConfig

    signing_key, source_key, source = issuance
    primary = signing_key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
    secondary = Ed25519PrivateKey.generate()
    secondary_public = secondary.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
    monkeypatch.setattr(licensing, "_public_key_hex", lambda: primary)
    monkeypatch.setattr(license_pubkey, "FREE_PUBLIC_KEY_HEX", secondary_public, raising=False)
    monkeypatch.setattr(licensing, "current_device_id", lambda: "DEV-123")
    license_path = tmp_path / "license.lic"
    bundle = tmp_path / "reusable.bundle"
    builder.main(["--edition", "free", "--output", str(bundle), "--version", "1"])
    target = tmp_path / "config"
    monkeypatch.setenv("GMAIL_LICENSE_FILE", str(license_path))
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    for token in (signed_token(signing_key, "first"), signed_trial_token(secondary),
                  signed_token(signing_key, "renewed")):
        license_path.write_text(token, encoding="utf-8")
        monkeypatch.setattr(sys, "argv", ["mailtiday", "--install-resource-bundle", str(bundle)])
        release_main.main()
        release_main.validate_release_resources(tmp_path)
        encrypted = (target / "categories.enc").read_bytes()
        policy = Fernet(content_key.license_content_key(token)).decrypt(encrypted)
        assert b"Free demo policy" in policy
        assert b"contents of categories.enc" not in policy
        monkeypatch.setenv("GMAIL_AGENT_COMPILED", "1")
        categories = CategoryConfig(str(target))
        assert len(categories.get_categories()) == 7
        assert all(categories.get_forced_action(name) == "KEEP" for name in categories.get_categories())
        for name in bundles.RESOURCE_NAMES:
            assert b"contents of" not in Fernet(content_key.license_content_key(token)).decrypt(
                (target / name).read_bytes())
        with pytest.raises(InvalidToken):
            Fernet(source_key).decrypt(encrypted)


def test_reusable_bundle_requires_a_valid_installed_license(issuance, monkeypatch, tmp_path):
    _, _, source = issuance
    bundle = tmp_path / "reusable.bundle"
    builder.main(["--edition", "free", "--output", str(bundle), "--version", "1"])
    target = tmp_path / "config"
    with pytest.raises(ValueError, match="license content key"):
        bundles.install_resource_bundle(bundle, target)
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GMAIL_LICENSE_FILE", str(tmp_path / "missing.lic"))
    monkeypatch.setattr(sys, "argv", ["mailtiday", "--install-resource-bundle", str(bundle)])
    with pytest.raises(LicenseError, match="Cannot read license"):
        release_main.main()
    (tmp_path / "missing.lic").write_text(signed_token(Ed25519PrivateKey.generate(), "forged"))
    with pytest.raises(LicenseError, match="signature"):
        release_main.main()
    assert not list(target.glob("*.enc"))


def test_pro_builder_personalizes_for_one_license(issuance, tmp_path):
    signing_key, _, source = issuance
    token = signed_token(signing_key, "first")
    license_path = tmp_path / "license.lic"
    license_path.write_text(token, encoding="utf-8")
    bundle = tmp_path / "pro.bundle"
    builder.main(["--edition", "pro", "--source-dir", str(source), "--output", str(bundle),
                  "--license-file", str(license_path), "--version", "1"])
    with pytest.raises(ValueError, match="does not match"):
        bundles.install_resource_bundle(bundle, tmp_path / "config",
                                        content_key=content_key.license_content_key(
                                            signed_token(signing_key, "another")))
    bundles.install_resource_bundle(bundle, tmp_path / "config",
                                    content_key=content_key.license_content_key(token))


def test_customer_derives_bundle_key_from_license_and_reads_prompt(issuance, monkeypatch, tmp_path):
    signing_key, _, source = issuance
    license_path = tmp_path / "license.lic"
    license_path.write_text(
        f"# Customer's downloaded Pro license\n{signed_token(signing_key, 'customer')}\n",
        encoding="utf-8",
    )
    bundle_path = tmp_path / "customer.bundle"
    builder.main(["--edition", "pro", "--source-dir", str(source),
                  "--license-file", str(license_path), "--output", str(bundle_path),
                  "--version", "1"])

    def seller_key_unavailable(*args, **kwargs):
        pytest.fail("Customer decryption must not access seller keys")

    monkeypatch.setattr(builder, "load_private_key", seller_key_unavailable)
    monkeypatch.setattr(builder, "resource_key", seller_key_unavailable)
    monkeypatch.setenv("GMAIL_LICENSE_FILE", str(license_path))
    with ZipFile(bundle_path) as bundle:
        encrypted_prompt = bundle.read("fallback.enc")
    customer_key = content_key.current_content_key()
    prompt_text = Fernet(customer_key).decrypt(encrypted_prompt).decode("utf-8")
    assert prompt_text == "contents of fallback.enc"
    print(f"RESULT: Customer license alone derives the key; decrypted test prompt: {prompt_text}")

    license_path.write_text(signed_token(signing_key, "other-customer"), encoding="utf-8")
    with pytest.raises(InvalidToken):
        Fernet(content_key.current_content_key()).decrypt(encrypted_prompt)


def test_free_builder_rejects_pro_source_directory(issuance, tmp_path):
    _, _, source = issuance
    with pytest.raises(SystemExit):
        builder.main(["--edition", "free", "--source-dir", str(source),
                      "--output", str(tmp_path / "free.bundle"), "--version", "1"])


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
    with pytest.raises(ValueError, match="complete resource bundle"):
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
                                  source_key=source_key, reusable=True)
    target = tmp_path / "user" / "config"
    bundles.install_resource_bundle(bundle, target, content_key=content_key.current_content_key(),
                                    require_complete=True)
    assert CategoryConfig(str(target)).get_default_action("OTHER") == "KEEP"
    assert PromptManager(str(target), _resolve_encryption_key())._fallback_prompt == "Use this prompt"
    assert PromptSecure(str(target)).get_prompt() == "Use this prompt"


def test_expired_trial_is_issuable_but_not_usable_at_runtime(issuance, monkeypatch):
    signing_key = Ed25519PrivateKey.generate()
    public_key = signing_key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
    monkeypatch.setattr(licensing, "_free_public_key_hex", lambda: public_key)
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
