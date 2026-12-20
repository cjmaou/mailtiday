import json
import subprocess
import sys
from datetime import date, timedelta
from zipfile import ZipFile

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import release_main
import utils.license as licensing
import utils.license_pubkey as license_pubkey
import utils.resource_bundle as bundles
from scripts import build_resource_bundle as builder
from utils.license import b64e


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


def public(key):
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def test_license_tool_without_arguments_displays_help():
    result = subprocess.run(
        [sys.executable, "scripts/license_tool.py"],
        capture_output=True, text=True, check=True,
    )
    assert "usage:" in result.stdout
    assert "display the unverified license payload" in result.stdout
    assert "check a license file" in result.stdout
    assert not result.stderr


def test_inspect_displays_unverified_license_payload(tmp_path):
    payload = {"edition": "pro", "email": "buyer@example.test", "lic": "L-123"}
    license_file = tmp_path / "license.lic"
    license_file.write_text(f"  # comment\n\n{b64e(json.dumps(payload).encode())}.c2ln\n", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "scripts/license_tool.py", "inspect", str(license_file)],
        capture_output=True, text=True, check=True,
    )
    assert json.loads(result.stdout) == payload
    assert "unverified" in result.stderr


@pytest.mark.parametrize("token", ["", "not-a-token", "e30.", "!!!!.c2ln", "W10.c2ln", "eA.c2ln"])
def test_inspect_rejects_malformed_license(tmp_path, token):
    license_file = tmp_path / "license.lic"
    license_file.write_text(token, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "scripts/license_tool.py", "inspect", str(license_file)],
        capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert "Cannot inspect license:" in result.stderr
    assert not result.stdout


@pytest.mark.parametrize("empty", [False, True])
def test_missing_or_empty_static_free_identifies_the_free_file(tmp_path, empty):
    print("TEST: The default static Free license is missing or empty.")
    print("EXPECTED: The error identifies free.lic, not a missing or empty Pro license.")
    path = tmp_path / "free.lic"
    if empty:
        path.write_text("", encoding="utf-8")
    with pytest.raises(licensing.LicenseError) as error:
        licensing.load_free_license(path)
    assert str(path) in str(error.value)
    assert ("free.lic is empty" if empty else "no free.lic found") in str(error.value)
    assert "pro.lic" not in str(error.value)
    print("RESULT: The rejected Free input is named correctly; verification is not bypassed.")


def test_license_keys_are_restricted_to_their_editions(monkeypatch):
    pro_key, old_pro_key, free_key, unknown_key = [Ed25519PrivateKey.generate() for _ in range(4)]
    monkeypatch.setattr(licensing, "_public_key_hex", lambda: public(pro_key))
    monkeypatch.setattr(license_pubkey, "FREE_PUBLIC_KEY_HEX", public(free_key), raising=False)
    monkeypatch.setattr(license_pubkey, "LEGACY_PRO_PUBLIC_KEY_HEXES", (public(old_pro_key),))
    monkeypatch.setattr(licensing, "current_device_id", lambda: "DEV-123")
    assert licensing.evaluate_token(signed_token(pro_key, "pro")).licensed
    assert licensing.evaluate_token(signed_token(old_pro_key, "old-pro")).licensed
    assert not licensing.evaluate_token(signed_trial_token(free_key)).trial_valid
    for token in (signed_token(free_key, "forged-pro"), signed_trial_token(pro_key), signed_trial_token(old_pro_key),
                  signed_token(unknown_key, "unknown"), signed_trial_token(unknown_key)):
        result = licensing.evaluate_token(token)
        assert not result.licensed and not result.trial_valid
    assert not licensing.evaluate_token(signed_trial_token(pro_key), public_key_hex=public(pro_key)).trial_valid
    assert not licensing.evaluate_token(signed_trial_token(old_pro_key), public_key_hex=public(old_pro_key)).trial_valid
    legacy = json.dumps({"v": 1, "lic": "legacy", "email": "buyer@example.test",
                         "updates_until": "2099-12-31"}).encode()
    assert not licensing.evaluate_token(f"{b64e(legacy)}.{b64e(free_key.sign(legacy))}").licensed
    monkeypatch.setattr(license_pubkey, "FREE_PUBLIC_KEY_HEX", public(pro_key))
    assert licensing.evaluate_token(signed_token(pro_key, "same-key")).licensed
    monkeypatch.setattr(license_pubkey, "FREE_PUBLIC_KEY_HEX", public(old_pro_key))
    assert licensing.evaluate_token(signed_token(pro_key, "shared-legacy-key")).licensed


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


def test_smoke_test_requires_pro_verification_key(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(release_main, "configure_runtime", lambda **kwargs: tmp_path)
    monkeypatch.setattr(release_main.importlib, "import_module", lambda name: None)
    monkeypatch.setattr(sys, "argv", ["mailtiday", "--smoke-test"])
    for pro in ("", "not-hex"):
        monkeypatch.setattr(licensing, "_public_key_hex", lambda: pro)
        with pytest.raises(RuntimeError, match="Pro"):
            release_main.main()
    monkeypatch.setattr(licensing, "_public_key_hex", lambda: "11" * 32)
    release_main.main()
    assert '"status": "ok"' in capsys.readouterr().out


@pytest.fixture
def issuance(monkeypatch, tmp_path):
    signing_key = Ed25519PrivateKey.generate()
    source = tmp_path / "source"
    source.mkdir()
    for name in bundles.RESOURCE_NAMES:
        (source / name).write_text(f"contents of {name}", encoding="utf-8")
    monkeypatch.setattr(builder, "load_private_key", lambda _: signing_key)
    monkeypatch.setattr(builder, "_public_key_hex", lambda: public(signing_key))
    monkeypatch.setattr(bundles, "_public_key_hex", lambda: public(signing_key))
    monkeypatch.setattr(licensing, "_public_key_hex", lambda: public(signing_key))
    return signing_key, source


def test_plaintext_resources_survive_license_renewal_without_reinstallation(issuance, monkeypatch, tmp_path):
    print("TEST: Renewing a license must not re-encrypt or replace prompt resources.")
    print("EXPECTED: The same signed plaintext deployment verifies before and after renewal.")
    signing_key, source = issuance
    bundle = tmp_path / "resources.bundle"
    bundles.build_resource_bundle(source, bundle, "1", signing_key)
    data = tmp_path / "data"
    license_path = tmp_path / "license.lic"
    monkeypatch.setenv("GMAIL_LICENSE_FILE", str(license_path))
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(data))
    monkeypatch.setattr(sys, "argv", ["mailtiday", "--install-resource-bundle", str(bundle)])
    release_main.main()
    before = {path.name: path.read_bytes() for path in (data / "config").iterdir()}
    for license_id in ("first", "renewed"):
        license_path.write_text(signed_token(signing_key, license_id), encoding="utf-8")
        release_main.validate_release_resources(data)
        assert licensing.load_license().licensed
    assert before == {path.name: path.read_bytes() for path in (data / "config").iterdir()}
    print("RESULT: Renewal leaves authenticated resources unchanged; licensing still verifies separately.")


def test_free_bundle_and_compiled_loaders_need_no_vault_or_license_key(issuance, monkeypatch, tmp_path):
    from gmail.category_config import CategoryConfig
    from gmail.prompt_manager import PromptManager
    from gmail.prompt_secure import PromptSecure

    print("TEST: A clean compiled profile loads signed Free prompt resources without any prompt key.")
    print("EXPECTED: Plaintext categories and prompts load, while arbitrary packaged-resource edits are blocked.")
    bundle = tmp_path / "free.bundle"
    builder.main(["--edition", "free", "--output", str(bundle), "--version", "1"])
    target = tmp_path / "config"
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GMAIL_LICENSE_FILE", str(tmp_path / "missing.lic"))
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    monkeypatch.setattr("utils.secrets_vault.get_secret", lambda *args, **kwargs: pytest.fail("No prompt vault access"))
    bundles.install_resource_bundle(bundle, target, require_complete=True)
    canonical = CategoryConfig(str(builder.ROOT / "config"))
    monkeypatch.setenv("GMAIL_AGENT_COMPILED", "1")
    categories = CategoryConfig(str(target))
    assert categories.get_categories() == canonical.get_categories()
    manager = PromptManager(str(target))
    cache = PromptSecure(str(target))
    assert manager.get_classification_prompt() == cache.get_prompt()
    assert not manager.set_classification_prompt("unsigned change")
    assert not manager.add_template("100", {"name": "unsigned change"})
    assert not manager.delete_template("100")
    with pytest.raises(RuntimeError, match="read-only"):
        cache.load_prompts({"system_prompt": "unsigned change"})
    release_main.validate_release_resources(tmp_path)
    assert not licensing.load_license().licensed
    print("RESULT: All compiled prompt loaders are keyless; signature checks and license gates remain separate.")


def test_pro_builder_signs_reusable_plaintext_without_customer_license(issuance, tmp_path):
    _, source = issuance
    bundle = tmp_path / "pro.bundle"
    builder.main(["--edition", "pro", "--source-dir", str(source),
                  "--output", str(bundle), "--version", "1"])
    with ZipFile(bundle) as archive:
        assert archive.read("classification_prompt.txt") == b"contents of classification_prompt.txt"
    bundles.install_resource_bundle(bundle, tmp_path / "config", require_complete=True)
    bundles.validate_resource_directory(tmp_path / "config")


@pytest.mark.parametrize("loader", ["categories", "manager", "cache"])
def test_compiled_loaders_reject_unsigned_source_fallback(tmp_path, monkeypatch, loader):
    from gmail.category_config import CategoryConfig
    from gmail.prompt_manager import PromptManager
    from gmail.prompt_secure import PromptSecure

    monkeypatch.setenv("GMAIL_AGENT_COMPILED", "1")
    (tmp_path / "categories.yaml").write_text("categories: {}")
    constructors = {"categories": CategoryConfig, "manager": PromptManager, "cache": PromptSecure}
    with pytest.raises(FileNotFoundError, match="manifest.json"):
        constructors[loader](str(tmp_path))


def test_compiled_category_override_cannot_select_unsigned_policy(issuance, monkeypatch, tmp_path):
    from gmail.category_config import CategoryConfig

    bundle = tmp_path / "free.bundle"
    builder.main(["--edition", "free", "--output", str(bundle), "--version", "1"])
    target = tmp_path / "config"
    bundles.install_resource_bundle(bundle, target, require_complete=True)
    (target / "custom.yaml").write_text("categories: {}")
    monkeypatch.setenv("GMAIL_AGENT_COMPILED", "1")
    monkeypatch.setenv("GMAIL_PROJ_CONFIG_CATEGORIES", "custom.yaml")
    with pytest.raises(ValueError, match="signed categories.yaml"):
        CategoryConfig(str(target))


def test_resource_signature_is_not_bypassed_by_a_patched_license_gate(issuance, monkeypatch, tmp_path):
    _, source = issuance
    forged = tmp_path / "forged.bundle"
    bundles.build_resource_bundle(source, forged, "1", Ed25519PrivateKey.generate())
    monkeypatch.setattr(licensing, "evaluate_token", lambda *args, **kwargs: licensing.License(True, "pro", ""))
    with pytest.raises(ValueError, match="signature is invalid"):
        bundles.install_resource_bundle(forged, tmp_path / "config")


def test_free_builder_rejects_pro_source_directory(issuance, tmp_path):
    _, source = issuance
    with pytest.raises(SystemExit):
        builder.main(["--edition", "free", "--source-dir", str(source),
                      "--output", str(tmp_path / "free.bundle"), "--version", "1"])


def test_relative_license_path_survives_runtime_directory_change(issuance, monkeypatch, tmp_path):
    signing_key, _ = issuance
    (tmp_path / "license.lic").write_text(signed_token(signing_key, "first"), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GMAIL_LICENSE_FILE", "license.lic")
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path / "user"))
    data = release_main.configure_runtime()
    monkeypatch.chdir(data)
    assert licensing.load_license().licensed


def test_vault_setup_keeps_credentials_without_generating_a_prompt_key(monkeypatch):
    from unittest.mock import Mock
    from utils import secrets_vault

    print("TEST: Credential setup no longer requests or creates a prompt-encryption key.")
    print("EXPECTED: Only Gmail/Telegram credential prompts; existing vault entries remain intact.")
    existing = {"GMAIL_EMAIL": "test@example.com", "ENCRYPTION_KEY": "unused-old-value"}
    monkeypatch.setattr(secrets_vault, "_KEYRING_AVAILABLE", True)
    monkeypatch.setattr(secrets_vault, "_ensure_usable_backend", lambda: True)
    monkeypatch.setattr(secrets_vault, "protected_keyring", lambda: secrets_vault.keyring)
    monkeypatch.setattr(secrets_vault, "_backend_name", lambda: "test protected backend")
    monkeypatch.setattr(secrets_vault, "_load_vault_blob", lambda **kwargs: existing.copy())
    monkeypatch.setattr(secrets_vault, "_cache", None)
    prompts = []

    def keep_value(prompt):
        prompts.append(prompt)
        return ""

    monkeypatch.setattr("builtins.input", keep_value)
    monkeypatch.setattr("getpass.getpass", keep_value)
    save = Mock()
    monkeypatch.setattr(secrets_vault.keyring, "set_password", save)
    secrets_vault.setup_vault()
    assert len(prompts) == 4
    assert not any("Fernet" in prompt or "encryption" in prompt for prompt in prompts)
    assert json.loads(save.call_args.args[2]) == existing
    existing.pop("ENCRYPTION_KEY")
    secrets_vault.setup_vault()
    assert "ENCRYPTION_KEY" not in json.loads(save.call_args.args[2])
    print("RESULT: Credential protection is retained, no prompt key is generated, and old entries are preserved.")
