from types import SimpleNamespace
import json

from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from gmail import generate
from utils.license import License
from utils import license as licensing
import release_main


def test_trial_receipt_processing_has_no_side_effects(monkeypatch, tmp_path):
    monkeypatch.setattr(generate, "get_license", lambda: License(False, "trial", "test"))
    mark_read = Mock()
    monkeypatch.setattr(generate, "mark_email_read", mark_read)
    processor = generate.TransactionProcessor(
        SimpleNamespace(service=Mock()),
        SimpleNamespace(receipts_dir=tmp_path / "receipts"),
        Mock(),
    )
    result = processor.process_item({
        "primary_category": "FINANCE_EXPENSE", "action": "generate", "amount": 10,
    })
    assert result is None
    assert not (tmp_path / "receipts").exists()
    mark_read.assert_not_called()


def test_trial_cannot_call_receipt_writer_directly(monkeypatch, tmp_path):
    monkeypatch.setattr(generate, "get_license", lambda: License(False, "trial", "test"))
    context = generate.TransactionContext(
        {}, SimpleNamespace(service=Mock()),
        SimpleNamespace(receipts_dir=tmp_path / "receipts"), Mock(),
    )
    context.amount = 10
    handler = generate.CategoryValidationHandler()
    assert handler._generate_receipt(context) is False
    assert context.should_skip
    assert not (tmp_path / "receipts").exists()


def test_paid_receipt_writer(monkeypatch, tmp_path):
    monkeypatch.setattr(generate, "get_license", lambda: License(
        True, "pro", "", features=frozenset({"receipts"}),
    ))
    context = generate.TransactionContext(
        {}, SimpleNamespace(service=Mock()),
        SimpleNamespace(receipts_dir=tmp_path / "receipts"), Mock(),
    )
    context.amount = 10
    context.vendor = "Example"
    context.date = "2026-01-01"
    context.card = "1234"
    handler = generate.CategoryValidationHandler()
    assert handler._generate_receipt(context) is True
    assert len(list((tmp_path / "receipts").glob("*.json"))) == 1


def test_compiled_license_does_not_use_developer_license(monkeypatch, tmp_path):
    monkeypatch.delenv("GMAIL_LICENSE_FILE", raising=False)
    monkeypatch.setenv("GMAIL_AGENT_COMPILED", "1")
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path / "user"))
    monkeypatch.setattr(licensing, "PROJECT_ROOT", tmp_path)
    (tmp_path / "license.lic").write_text("developer-token", encoding="utf-8")
    result = licensing.load_license()
    assert not result.licensed
    assert str(tmp_path / "user" / "license.lic") in result.reason


def test_user_license_path(monkeypatch, tmp_path):
    monkeypatch.delenv("GMAIL_LICENSE_FILE", raising=False)
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    (tmp_path / "license.lic").write_text("customer-token", encoding="utf-8")
    evaluate = Mock(return_value=License(True, "pro", ""))
    monkeypatch.setattr(licensing, "evaluate_token", evaluate)
    assert licensing.load_license().licensed
    evaluate.assert_called_once_with("customer-token")


def test_trial_usage_requires_intact_protected_state(monkeypatch, tmp_path):
    from datetime import date
    import pytest
    from utils import trial_usage

    monkeypatch.setattr(trial_usage.Path, "home", lambda: tmp_path)
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    store = {}
    keyring = SimpleNamespace(
        get_password=lambda service, name: store.get((service, name)),
        set_password=lambda service, name, value: store.__setitem__((service, name), value),
    )
    monkeypatch.setattr(trial_usage, "_keyring", lambda: keyring)
    trial = License(False, "trial", "", license_id="T-123", trial_valid=True,
                    trial_start=date(2026, 11, 28), trial_until=date(2026, 12, 28))
    today = date(2026, 11, 28)
    assert trial_usage.reserve_trial_emails(trial, 45, today=today) == 45
    assert trial_usage.reserve_trial_emails(trial, 10, today=today) == 5
    assert trial_usage.remaining_trial_emails(trial, today=today) == 0
    assert trial_usage.remaining_trial_emails(trial, today=date(2026, 11, 29)) == 50
    assert trial_usage.reserve_trial_emails(trial, 1, today=date(2026, 11, 29)) == 1
    with pytest.raises(licensing.LicenseError, match="clock moved backwards"):
        trial_usage.remaining_trial_emails(trial, today=today)
    with pytest.raises(licensing.LicenseError, match="expired"):
        trial_usage.remaining_trial_emails(trial, today=date(2026, 12, 28))
    store[("gmail_agent_trial", "T-123")] = "{invalid"
    with pytest.raises(licensing.LicenseError, match="invalid"):
        trial_usage.remaining_trial_emails(trial, today=date(2026, 11, 29))
    store.clear()
    with pytest.raises(licensing.LicenseError, match="missing"):
        trial_usage.remaining_trial_emails(trial, today=date(2026, 11, 29))


def test_signed_trials_are_not_accepted(monkeypatch, tmp_path):
    from datetime import date
    import json
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw,
    ).hex()
    payload = json.dumps({
        "v": 1, "lic": "T-123", "email": "customer@example.com",
        "edition": "trial", "device_id": "DEV-123", "major_versions": [1],
        "trial_start": "2026-11-28", "trial_until": "2026-12-28", "daily_limit": 50,
    }).encode()
    token = licensing.b64e(payload) + "." + licensing.b64e(private_key.sign(payload))
    valid = licensing.evaluate_token(token, public_key_hex=public_key, expected_device_id="DEV-123")
    assert not valid.trial_valid and "start locally" in valid.reason
    wrong = licensing.evaluate_token(token, public_key_hex=public_key, expected_device_id="DEV-OTHER")
    assert not wrong.trial_valid


def test_trial_has_no_daily_processing_quota(monkeypatch, tmp_path):
    from datetime import date, timedelta
    import pytest
    from gmail.account_manager import _SingleAccountView
    from gmail.fetch import create_fetch_node
    from utils import trial_usage

    monkeypatch.setattr(trial_usage.Path, "home", lambda: tmp_path)
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    store = {}
    keyring = SimpleNamespace(
        get_password=lambda service, name: store.get((service, name)),
        set_password=lambda service, name, value: store.__setitem__((service, name), value),
    )
    monkeypatch.setattr(trial_usage, "_keyring", lambda: keyring)
    today = date.today()
    trial = License(False, "trial", "", license_id="T-123", trial_valid=True,
                    trial_start=today, trial_until=today + timedelta(days=30))
    messages = [{"id": str(i)} for i in range(60)]
    view = _SingleAccountView(Mock(), SimpleNamespace(fetch_all_unread=lambda: messages), trial, 50)
    fetch = create_fetch_node(view)
    monkeypatch.setenv("GMAIL_MAX_FETCH", "override")
    selected = fetch({"max_results": 50, "override": 10})["raw_messages"]
    assert len(selected) == 10
    selected = fetch({"max_results": 50, "override": 60})["raw_messages"]
    assert len(selected) == 60
    assert len(fetch({"max_results": 50})["raw_messages"]) == 50
    assert not store


def test_trial_storage_failure_and_concurrent_reservations(monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from datetime import date, timedelta
    import pytest
    from utils import trial_usage

    monkeypatch.setattr(trial_usage.Path, "home", lambda: tmp_path)
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    store = {}
    keyring = SimpleNamespace(
        get_password=lambda service, name: store.get((service, name)),
        set_password=lambda service, name, value: store.__setitem__((service, name), value),
    )
    monkeypatch.setattr(trial_usage, "_keyring", lambda: keyring)
    today = date.today()
    trial = License(False, "trial", "", license_id="T-123", trial_valid=True,
                    trial_start=today, trial_until=today + timedelta(days=30))
    with ThreadPoolExecutor(max_workers=8) as pool:
        counts = list(pool.map(lambda _: trial_usage.reserve_trial_emails(trial, 10), range(8)))
    assert sum(counts) == 50
    keyring.set_password = Mock(side_effect=RuntimeError("keyring unavailable"))
    with pytest.raises(licensing.LicenseError, match="Cannot save"):
        trial_usage.reserve_trial_emails(trial, 1)


def test_missing_trial_license_blocks_processing(monkeypatch):
    from gmail import account_manager

    client = SimpleNamespace(ensure_connected=Mock(return_value=True))
    manager = account_manager.GmailAccountManager.__new__(account_manager.GmailAccountManager)
    manager.clients = {"one@example.com": client}
    manager.llm_client = Mock()
    manager._heal_corrupted_trackers = Mock()
    manager._ensure_clients = Mock()
    monkeypatch.setattr(account_manager, "get_license", lambda: License(False, "trial", "no signed license"))
    result = manager.process_pending_emails()
    assert result["status"] == "trial_unavailable"
    assert "no signed license" in result["message"]
    client.ensure_connected.assert_not_called()


def test_seller_issues_portable_pro(monkeypatch, tmp_path):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from scripts import license_tool

    private_key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(license_tool, "load_private_key", lambda directory: private_key)
    issued = license_tool.create_pro_license("customer@example.com", tmp_path)
    public_key = private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw,
    ).hex()
    assert licensing.evaluate_token(issued.token, public_key_hex=public_key).licensed
    assert "device_id" not in licensing.verify_token(issued.token, public_key_hex=public_key)


def test_major_version_binding_rejects_ineligible_build():
    from datetime import date
    import json
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw,
    ).hex()
    payload = json.dumps({
        "v": 1,
        "lic": "major-one",
        "email": "customer@example.com",
        "updates_until": "2027-12-31",
        "edition": "pro",
        "major_versions": [1],
    }).encode()
    token = licensing.b64e(payload) + "." + licensing.b64e(private_key.sign(payload))

    assert licensing.evaluate_token(
        token,
        public_key_hex=public_key,
        build_date=date(2026, 11, 28),
        build_major=1,
    ).licensed
    assert not licensing.evaluate_token(
        token,
        public_key_hex=public_key,
        build_date=date(2026, 11, 28),
        build_major=2,
    ).licensed


def test_trial_allows_multiple_accounts(monkeypatch):
    from gmail import imap_client

    monkeypatch.setenv("LICENSE_TIER", "enterprise")
    monkeypatch.setattr(imap_client, "get_license", lambda: License(False, "trial", "test"))
    monkeypatch.setattr(imap_client, "get_secret", lambda name, default="": {
        "GMAIL_EMAIL": "first@example.com,second@example.com",
        "GMAIL_APP_PASSWORD": "first-password,second-password",
    }.get(name, default))
    assert [item["email"] for item in imap_client.get_all_imap_credentials()] == [
        "first@example.com", "second@example.com",
    ]


def test_release_runtime_uses_writable_user_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path / "user"))
    monkeypatch.delenv("GMAIL_AGENT_CONFIG_FILE", raising=False)
    monkeypatch.delenv("LLM_BACKEND", raising=False)
    assert release_main.configure_runtime() == tmp_path / "user"
    import os
    assert os.environ["GMAIL_AGENT_CONFIG_FILE"] == str(tmp_path / "user" / ".env")
    assert os.environ["LLM_BACKEND"] == "local"


@pytest.fixture
def signed_resources(monkeypatch, tmp_path):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    import utils.resource_bundle as resource_bundle

    signing_key = Ed25519PrivateKey.generate()
    public_key_hex = signing_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw,
    ).hex()
    monkeypatch.setattr(resource_bundle, "_public_key_hex", lambda: public_key_hex)
    source = tmp_path / "resource-source"
    source.mkdir()
    for name in resource_bundle.RESOURCE_NAMES:
        (source / name).write_bytes(b"packaged")
    bundle = tmp_path / "resources.bundle"
    resource_bundle.build_resource_bundle(source, bundle, "2026.11.09.1", signing_key)
    import json
    free_key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(licensing, "_free_public_key_hex", lambda: free_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw,
    ).hex())
    payload = json.dumps({
        "v": 1, "edition": "free", "lic": "FREE-TEST",
        "email": "free@example.test", "major_versions": [1],
    }).encode()
    (tmp_path / "free.lic").write_text(
        licensing.b64e(payload) + "." + licensing.b64e(free_key.sign(payload)), encoding="utf-8",
    )
    return source, bundle, signing_key


def test_prompt_staging_does_not_replace_customer_files(monkeypatch, tmp_path, signed_resources):
    monkeypatch.setattr(release_main, "__file__", str(tmp_path / "release_main.py"))
    monkeypatch.setenv("GMAIL_AGENT_COMPILED", "1")
    data_dir = tmp_path / "user"
    release_main.stage_prompts(data_dir)
    release_main.validate_release_resources(data_dir)
    target = data_dir / "config" / "categories.yaml"
    assert target.read_bytes() == b"packaged"
    target.write_bytes(b"customer")
    with pytest.raises(RuntimeError, match="checksum mismatch"):
        release_main.stage_prompts(data_dir)
    assert target.read_bytes() == b"customer"


def test_external_bundle_staging_and_explicit_update(monkeypatch, tmp_path, capsys, signed_resources):
    import sys
    import utils.resource_bundle as resource_bundle

    source, bundle, signing_key = signed_resources
    monkeypatch.setattr(release_main, "__file__", str(tmp_path / "mailtiday"))

    data_dir = tmp_path / "user"
    config_dir = data_dir / "config"
    config_dir.mkdir(parents=True)
    (config_dir / "categories.yaml").write_bytes(b"customer-version")
    release_main.stage_prompts(data_dir)
    assert (config_dir / "categories.yaml").read_bytes() == b"customer-version"

    update_bundle = tmp_path / "update.bundle"
    updated = b"updated categories"
    for name in resource_bundle.RESOURCE_NAMES:
        (source / name).write_bytes(updated)
    resource_bundle.build_resource_bundle(source, update_bundle, "2026.11.09.2", signing_key)
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(data_dir))
    monkeypatch.setattr(sys, "argv", ["mailtiday", "--install-resource-bundle", str(update_bundle)])
    release_main.main()

    assert (config_dir / "categories.yaml").read_bytes() == updated
    release_main.validate_release_resources(data_dir)
    backups = list((data_dir / "resource-backups").glob("*/categories.yaml"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == b"customer-version"
    assert "Installed resource bundle 2026.11.09.2" in capsys.readouterr().out


def test_compiled_resource_upgrade_backs_up_only_recognized_files(monkeypatch, tmp_path, signed_resources):
    import utils.resource_bundle as resource_bundle

    source, bundle, signing_key = signed_resources
    monkeypatch.setattr(release_main, "__file__", str(tmp_path / "release_main.py"))
    monkeypatch.setenv("GMAIL_AGENT_COMPILED", "1")
    data = tmp_path / "user"
    config = data / "config"
    config.mkdir(parents=True)
    (config / "categories.yaml").write_bytes(b"old categories")
    (config / "custom.json").write_bytes(b"user data")

    release_main.stage_prompts(data)
    backups = list((data / "resource-backups").glob("*/categories.yaml"))
    assert len(backups) == 1 and backups[0].read_bytes() == b"old categories"
    assert (config / "custom.json").read_bytes() == b"user data"
    release_main.stage_prompts(data)
    assert len(list((data / "resource-backups").iterdir())) == 1

    (source / "categories.yaml").write_bytes(b"new categories")
    resource_bundle.build_resource_bundle(source, bundle, "next", signing_key)
    release_main.stage_prompts(data)
    assert (config / "categories.yaml").read_bytes() == b"new categories"
    assert (config / "custom.json").read_bytes() == b"user data"
    assert {path.read_bytes() for path in (data / "resource-backups").glob("*/categories.yaml")} == {
        b"old categories", b"packaged",
    }


def test_compiled_keeps_explicit_signed_update_until_new_release(monkeypatch, tmp_path, signed_resources):
    import utils.resource_bundle as resource_bundle

    source, _, signing_key = signed_resources
    monkeypatch.setattr(release_main, "__file__", str(tmp_path / "release_main.py"))
    monkeypatch.setenv("GMAIL_AGENT_COMPILED", "1")
    data = tmp_path / "user"
    release_main.stage_prompts(data)
    (source / "categories.yaml").write_bytes(b"explicit update")
    update = tmp_path / "update.bundle"
    resource_bundle.build_resource_bundle(source, update, "update", signing_key)
    resource_bundle.install_resource_bundle(update, data / "config", require_complete=True)
    release_main.stage_prompts(data)
    assert (data / "config" / "categories.yaml").read_bytes() == b"explicit update"


def test_windows_single_instance_lock(monkeypatch, tmp_path):
    import sys
    import main as agent

    locking = Mock()
    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(locking=locking, LK_NBLCK=1))
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(agent, "_lock_file_handle", None)
    try:
        agent._acquire_single_instance_lock(SimpleNamespace(cache_dir=tmp_path))
        locking.assert_called_once()
        assert locking.call_args.args[1:] == (1, 1)
    finally:
        if agent._lock_file_handle is not None:
            agent._lock_file_handle.close()


@pytest.mark.parametrize("status,message", [
    ("success", ""),
    ("trial_unavailable", "No signed license found."),
    ("trial_daily_limit_reached", "Free limit reached: 50 emails per day."),
    ("invalid_result", ""),
])
def test_startup_scan_only_reports_success_for_a_successful_scan(monkeypatch, tmp_path, status, message):
    import main as agent
    import master_orchestrator
    from utils import env_loader, profile_lifecycle, runtime_paths, secrets_vault
    from gmail import settings as gmail_settings

    print("TEST: Startup receives a successful or license/quota-blocked scan result.")
    print("EXPECTED: Only success gets a success message; blocked scans expose their reason.")
    manager = Mock()
    manager.process_all.return_value = (
        None if status == "invalid_result" else {"status": status, "message": message, "scanned": 0}
    )
    monkeypatch.setattr(master_orchestrator, "MasterOrchestrator",
                        Mock(return_value=SimpleNamespace(gmail_manager=manager)))
    monkeypatch.setattr(agent, "_master_orchestrator", None)
    monkeypatch.setattr(env_loader, "load_project_env", Mock())
    monkeypatch.setattr(runtime_paths, "resolve_data_dir", lambda: tmp_path)
    monkeypatch.setattr(profile_lifecycle, "ensure_profile_access", Mock())
    monkeypatch.setattr(gmail_settings, "get_settings", lambda: SimpleNamespace())
    monkeypatch.setattr(agent, "_configure_logging", Mock())
    monkeypatch.setattr(agent, "_acquire_single_instance_lock", Mock())
    monkeypatch.setattr(licensing, "get_license", lambda: License(True, "pro", ""))
    monkeypatch.setattr(secrets_vault, "get_secret", Mock(return_value=None))
    monkeypatch.setattr(agent.signal, "signal", Mock())
    monkeypatch.setattr(agent.time, "sleep", Mock(side_effect=KeyboardInterrupt))
    log = agent.logging.getLogger("main")
    info, warning, error = Mock(), Mock(), Mock()
    monkeypatch.setattr(log, "info", info)
    monkeypatch.setattr(log, "warning", warning)
    monkeypatch.setattr(log, "error", error)

    agent.main()

    success_messages = [call for call in info.call_args_list if "completed successfully" in call.args[0]]
    assert bool(success_messages) == (status == "success")
    if status == "invalid_result":
        error.assert_called_once()
    elif status != "success":
        assert any(status in str(call.args) and message in str(call.args)
                   for call in warning.call_args_list)
    manager.start_polling.assert_called_once()
    print("RESULT: Startup reporting matches the scan outcome; polling can retry.")


def test_build_command_only_includes_allowlisted_resources(tmp_path):
    from scripts.build_release import build_command

    command = build_command(tmp_path, 2)
    data_options = [option for option in command if option.startswith("--include-data-files=")]
    assert len(data_options) == 2
    assert "--mode=onefile" in command
    assert not any(option.endswith("=free.lic") for option in data_options)
    assert not any(option.endswith("=google-oauth-client.json") for option in data_options)
    assert not any(option.endswith("=.env") or "config.env" in option or "license.lic" in option or "/secret/" in option for option in command)
    assert not any("/config/" in option for option in data_options)
    assert "--include-package=llama_cpp" in command
    assert "--include-package=mcp_servers" in command
    assert not any("llama.nuitka-package.config.yml" in option for option in command)
    assert "--lto=yes" in command
    assert "--python-flag=no_docstrings" in command
    assert any(option in command for option in ("--output-filename=mailtiday", "--output-filename=mailtiday.exe"))
    assert any(option.endswith("=.env.example") for option in data_options)
    assert any(option.endswith("=resources.bundle") for option in data_options)
    assert not any("=docs/" in option or "=doc/" in option for option in data_options)
    assert "--nofollow-import-to=tests,testcase,pytest,scripts,secret,doc,docs" in command
    assert not any("readme-agent.txt" in option for option in data_options)


@pytest.mark.parametrize("version", ["invalid", "2.0.0"])
def test_build_rejects_invalid_or_mismatched_application_version(monkeypatch, capsys, version):
    from scripts import build_release

    monkeypatch.setattr(build_release, "APP_VERSION", version)
    monkeypatch.setattr(build_release, "APP_MAJOR_VERSION", 1)
    with pytest.raises(SystemExit) as result:
        build_release.main(["--dry-run"])
    assert result.value.code == 2
    assert "version" in capsys.readouterr().err


def test_release_audit_rejects_sensitive_files(tmp_path):
    import pytest
    from scripts.build_release import audit_distribution

    (tmp_path / "config.env").write_text("private", encoding="utf-8")
    with pytest.raises(RuntimeError, match="config.env"):
        audit_distribution(tmp_path)

    (tmp_path / "config.env").unlink()
    (tmp_path / ".env").write_text("private", encoding="utf-8")
    with pytest.raises(RuntimeError, match=r"\.env"):
        audit_distribution(tmp_path)


def test_release_audit_rejects_encrypted_resources(tmp_path):
    from scripts.build_release import audit_distribution

    (tmp_path / "mailtiday").write_bytes(b"executable")
    (tmp_path / "categories.enc").write_bytes(b"encrypted")
    with pytest.raises(RuntimeError, match="categories.enc"):
        audit_distribution(tmp_path)


def test_release_audit_rejects_external_resources(tmp_path, signed_resources):
    from scripts.build_release import audit_distribution
    import utils.resource_bundle as resource_bundle

    _, bundle, _ = signed_resources
    distribution = tmp_path / "distribution"
    resource_bundle.install_resource_bundle(bundle, distribution / "config", require_complete=True)
    (distribution / "mailtiday").write_bytes(b"binary")
    with pytest.raises(RuntimeError, match="config/"):
        audit_distribution(distribution)


def test_release_audit_rejects_development_directories_even_without_source_files(tmp_path):
    import pytest
    from scripts.build_release import audit_distribution, FORBIDDEN_DIRECTORIES

    for directory in FORBIDDEN_DIRECTORIES:
        path = tmp_path / directory
        path.mkdir()
        with pytest.raises(RuntimeError, match=directory):
            audit_distribution(tmp_path)
        path.rmdir()


def test_release_inventory_counts_nested_files_only(tmp_path):
    from scripts.build_release import distribution_inventory

    (tmp_path / "mailtiday").write_bytes(b"binary")
    (tmp_path / "resources.bundle").write_bytes(b"bundle")
    native = tmp_path / "llama_cpp" / "lib"
    native.mkdir(parents=True)
    (native / "libllama.so").write_bytes(b"native")
    inventory = distribution_inventory(tmp_path)
    assert inventory["file_count"] == 3
    assert inventory["files_by_top_level"] == {"[root]": 2, "llama_cpp": 1}
    assert inventory["root_files"] == ["mailtiday", "resources.bundle"]


def test_release_audit_cli_rejects_empty_executable(tmp_path):
    import pytest
    from scripts.build_release import main
    import sys

    (tmp_path / ("mailtiday.exe" if sys.platform == "win32" else "mailtiday")).touch()
    with pytest.raises(SystemExit) as result:
        main(["--audit-dir", str(tmp_path)])
    assert result.value.code == 2


def test_release_audit_cli_requires_packaged_resources(tmp_path):
    import pytest
    from scripts.build_release import main
    import sys

    (tmp_path / ("mailtiday.exe" if sys.platform == "win32" else "mailtiday")).write_bytes(b"binary")
    with pytest.raises(SystemExit) as result:
        main(["--audit-dir", str(tmp_path)])
    assert result.value.code == 2


@pytest.mark.parametrize("empty", [False, True])
def test_release_audit_cli_requires_nonempty_installation_guide(tmp_path, capsys, empty):
    from scripts.build_release import DOCUMENT_NAMES, SETUP_NAMES, main
    import sys

    (tmp_path / ("mailtiday.exe" if sys.platform == "win32" else "mailtiday")).write_bytes(b"binary")
    for name in (*DOCUMENT_NAMES, *SETUP_NAMES):
        if name != "USER_INSTALL.md" or empty:
            (tmp_path / name).write_bytes(b"" if name == "USER_INSTALL.md" else b"file")
    with pytest.raises(SystemExit) as result:
        main(["--audit-dir", str(tmp_path)])
    assert result.value.code == 2
    assert "USER_INSTALL.md" in capsys.readouterr().err


def test_release_audit_cli_prints_actual_inventory(monkeypatch, tmp_path, capsys):
    import json
    from scripts import build_release
    from scripts.build_release import DOCUMENT_NAMES, SETUP_NAMES
    import sys

    distribution = tmp_path / "distribution"
    distribution.mkdir()
    for name in ("mailtiday.exe" if sys.platform == "win32" else "mailtiday",
                 *DOCUMENT_NAMES, *SETUP_NAMES):
        (distribution / name).write_bytes(b"file")
    verify = Mock()
    monkeypatch.setattr(build_release.subprocess, "run", verify)
    build_release.main(["--audit-dir", str(distribution)])
    executable = str(distribution / ("mailtiday.exe" if sys.platform == "win32" else "mailtiday"))
    assert verify.call_args_list == [
        call([executable, "--verify-google-oauth", "enabled"], check=True),
        call([executable, "--verify-embedded-resources"], check=True),
    ]
    assert json.loads(capsys.readouterr().out)["file_count"] == 1 + len(DOCUMENT_NAMES) + len(SETUP_NAMES)


@pytest.mark.parametrize(("config", "expected", "succeeds"), [
    ("valid", "enabled", True),
    ("without-secret", "enabled", False),
    (None, "disabled", True),
    (None, "enabled", False),
    ("valid", "disabled", False),
    ("invalid", "enabled", False),
])
def test_verify_embedded_google_oauth(monkeypatch, capsys, oauth_client_file, config, expected, succeeds):
    import sys
    from gmail import _embedded_oauth, account_auth
    from utils import runtime_mode

    value = oauth_client_file.read_text() if config in ("valid", "without-secret") else config
    if config == "without-secret":
        document = json.loads(oauth_client_file.read_text())
        del document["installed"]["client_secret"]
        value = json.dumps(document)
    monkeypatch.setattr(_embedded_oauth, "CLIENT_CONFIG", value)
    monkeypatch.setattr(runtime_mode, "is_compiled_release", lambda: True)
    monkeypatch.setattr(account_auth, "is_compiled_release", lambda: True)
    monkeypatch.setattr(sys, "argv", ["mailtiday", "--verify-google-oauth", expected])
    if succeeds:
        release_main.main()
    else:
        with pytest.raises(SystemExit) as result:
            release_main.main()
        assert result.value.code == 1
    captured = capsys.readouterr()
    assert "synthetic-public-desktop-value" not in captured.out + captured.err


def test_audit_rejects_separate_google_client_json(tmp_path):
    from scripts.build_release import audit_distribution

    (tmp_path / "google-oauth-client.json").write_text("{}")
    with pytest.raises(RuntimeError, match="google-oauth-client.json"):
        audit_distribution(tmp_path)


@pytest.mark.parametrize("name", ["INSTALL.md", "README.md"])
def test_audit_rejects_publisher_documents(tmp_path, name):
    from scripts.build_release import audit_distribution

    (tmp_path / name).write_text("publisher instructions")
    with pytest.raises(RuntimeError, match=name):
        audit_distribution(tmp_path)


def test_verify_embedded_resources_rejects_tampering(monkeypatch, tmp_path, signed_resources):
    import sys
    from utils import runtime_mode

    _, bundle, _ = signed_resources
    monkeypatch.setattr(runtime_mode, "is_compiled_release", lambda: True)
    monkeypatch.setattr(release_main, "__file__", str(tmp_path / "release_main.py"))
    monkeypatch.setattr(sys, "argv", ["mailtiday", "--verify-embedded-resources"])
    release_main.main()
    bundle.write_bytes(b"invalid")
    with pytest.raises(SystemExit) as result:
        release_main.main()
    assert result.value.code == 1


def test_release_audit_allows_only_certifi_public_bundle(monkeypatch, tmp_path):
    import pytest
    from scripts.build_release import audit_distribution

    certificates = tmp_path / "certifi"
    certificates.mkdir()
    (certificates / "cacert.pem").write_text("public CA certificates", encoding="utf-8")
    audit_distribution(tmp_path)
    (tmp_path / "private.pem").write_text("private key", encoding="utf-8")
    with pytest.raises(RuntimeError, match="private.pem"):
        audit_distribution(tmp_path)


def test_source_mcp_keeps_project_working_directory(monkeypatch, tmp_path):
    from gmail import mcp_gmail_client

    monkeypatch.delenv("GMAIL_AGENT_COMPILED", raising=False)
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    params = mcp_gmail_client.default_server_params()
    assert params.args == ["-m", "mcp_servers.gmail_server"]
    assert params.cwd == str(mcp_gmail_client.PROJECT_ROOT)


def test_compiled_mcp_launches_own_executable(monkeypatch, tmp_path):
    from gmail import mcp_gmail_client

    monkeypatch.setenv("GMAIL_AGENT_COMPILED", "1")
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(mcp_gmail_client, "application_executable", lambda: "/release/mailtiday")
    params = mcp_gmail_client.default_server_params()
    assert params.command == "/release/mailtiday"
    assert params.args == ["--mcp-server"]
    assert params.cwd == str(tmp_path)
    assert params.env["GMAIL_AGENT_COMPILED"] == "1"


def test_mailtiday_cli_help(monkeypatch, capsys):
    import sys
    import pytest

    monkeypatch.setattr(sys, "argv", ["mailtiday", "--help"])
    with pytest.raises(SystemExit) as result:
        release_main.main()
    assert result.value.code == 0
    assert "MailTiday - local AI email assistant" in capsys.readouterr().out


def test_mailtiday_license_keeps_existing_signed_tokens():
    import json
    from datetime import date
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw,
    ).hex()
    payload = json.dumps({
        "v": 1, "lic": "existing-license", "email": "customer@example.com",
        "updates_until": "2026-12-31", "edition": "pro",
    }).encode()
    token = licensing.b64e(payload) + "." + licensing.b64e(private_key.sign(payload))
    result = licensing.evaluate_token(token, public_key_hex=public_key, build_date=date(2026, 11, 8))
    assert result.licensed
    assert result.allows("receipts")
    assert result.license_id == "existing-license"
    assert "MailTiday Pro" in licensing.upgrade_text("receipts")
    assert "Estimated expense records" in licensing.upgrade_text("receipts")


def test_seller_issues_mailtiday_license_with_compatible_payload(monkeypatch, tmp_path):
    from datetime import date
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from scripts import license_tool

    private_key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(license_tool, "load_private_key", lambda directory: private_key)
    destination = tmp_path / "license.lic"
    license_tool.cmd_issue(SimpleNamespace(
        email="customer@example.com", updates_until="2027-12-31", months=12,
        key_dir=tmp_path, out=destination,
    ))
    content = destination.read_text(encoding="utf-8")
    assert content.startswith("# MailTiday Pro license")
    assert "Perpetual use of eligible builds" in content
    assert "GMAIL_AGENT_DATA_DIR" in content
    assert "estimates, not merchant-issued receipts" in content
    public_key = private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw,
    ).hex()
    token = licensing._read_token(destination)
    result = licensing.evaluate_token(token, public_key_hex=public_key, build_date=date(2026, 11, 8))
    assert result.licensed
    assert result.email == "customer@example.com"
    assert (tmp_path / "issued.csv").is_file()


def test_runtime_reads_home_relative_paths_from_user_config(monkeypatch, tmp_path):
    import os
    from utils.runtime_paths import resolve_model_path

    monkeypatch.delenv("GMAIL_AGENT_DATA_DIR", raising=False)
    monkeypatch.delenv("AGENT_DATA_DIR", raising=False)
    monkeypatch.delenv("LLAMA_MODEL_PATH", raising=False)
    monkeypatch.setattr(release_main.Path, "home", lambda: tmp_path)
    config = tmp_path / ".gmail_agent" / ".env"
    config.parent.mkdir()
    config.write_text("AGENT_DATA_DIR=custom-data\nLLAMA_MODEL_PATH=llm/model.gguf\n", encoding="utf-8")
    monkeypatch.setenv("GMAIL_AGENT_CONFIG_FILE", str(config))
    # dotenv updates os.environ itself, so register these keys for test cleanup.
    monkeypatch.setenv("AGENT_DATA_DIR", "")
    monkeypatch.delenv("AGENT_DATA_DIR")
    assert release_main.configure_runtime() == tmp_path / "custom-data"
    assert os.environ["GMAIL_AGENT_DATA_DIR"] == str(tmp_path / "custom-data")
    assert resolve_model_path(tmp_path / "custom-data") == tmp_path / "custom-data/llm/model.gguf"


def test_install_creates_config_without_replacing_existing_overrides(monkeypatch, tmp_path):
    from pathlib import Path

    config = tmp_path / ".env"
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("GMAIL_AGENT_CONFIG_FILE", raising=False)
    assert release_main.configure_runtime(install=True) == tmp_path
    assert config.read_text() == (Path(release_main.__file__).parent / ".env.example").read_text()
    config.write_text("# customer overrides\n", encoding="utf-8")
    release_main.configure_runtime(install=True)
    assert config.read_text() == "# customer overrides\n"


def test_install_preserves_legacy_config_without_creating_another_file(monkeypatch, tmp_path):
    import os

    legacy = tmp_path / "config.env"
    legacy.write_text("# existing customer configuration\n", encoding="utf-8")
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("GMAIL_AGENT_CONFIG_FILE", raising=False)

    release_main.configure_runtime(install=True)

    assert os.environ["GMAIL_AGENT_CONFIG_FILE"] == str(legacy)
    assert legacy.read_text() == "# existing customer configuration\n"
    assert not (tmp_path / ".env").exists()


def test_dotenv_takes_precedence_over_legacy_config(monkeypatch, tmp_path):
    from utils import env_loader

    (tmp_path / ".env").write_text("EMAIL_CHECK_INTERVAL=90\n", encoding="utf-8")
    (tmp_path / "config.env").write_text("EMAIL_CHECK_INTERVAL=300\n", encoding="utf-8")
    monkeypatch.delenv("GMAIL_AGENT_CONFIG_FILE", raising=False)
    monkeypatch.delenv("EMAIL_CHECK_INTERVAL", raising=False)
    monkeypatch.setattr(env_loader, "_PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(env_loader, "ENV_FILE_PATH", env_loader.ENV_FILE_PATH)
    monkeypatch.setattr(env_loader, "_loaded", env_loader._loaded)

    assert env_loader.load_project_env(force=True) == tmp_path / ".env"
    import os
    assert os.environ["EMAIL_CHECK_INTERVAL"] == "90"
    monkeypatch.setenv("EMAIL_CHECK_INTERVAL", "120")
    env_loader.load_project_env(force=True)
    assert os.environ["EMAIL_CHECK_INTERVAL"] == "120"


def test_model_download_is_atomic_and_reuses_existing_file(monkeypatch, tmp_path, capsys):
    import hashlib
    import io
    from utils import model_setup

    model = b"GGUF" + b"test model bytes"
    monkeypatch.setenv("LLAMA_MODEL_PATH", "llm/model.gguf")
    monkeypatch.setenv("LLM_MODEL_URL", "https://example.com/model.gguf")
    monkeypatch.setenv("LLM_MODEL_SHA256", hashlib.sha256(model).hexdigest())
    response = io.BytesIO(model)
    response.headers = {"Content-Length": str(len(model))}
    response.geturl = lambda: "https://example.com/model.gguf"
    request = Mock(return_value=response)
    monkeypatch.setattr(model_setup, "urlopen", request)
    path = model_setup.ensure_model(tmp_path, download=True)
    assert path == tmp_path / "llm/model.gguf"
    assert path.read_bytes() == model
    assert not list(path.parent.glob("*.part"))
    assert model_setup.ensure_model(tmp_path, download=True) == path
    assert "Existing model checksum verified; skipping download." in capsys.readouterr().out
    request.assert_called_once()


@pytest.mark.parametrize("with_total", [True, False])
def test_model_download_reports_throttled_progress(monkeypatch, tmp_path, capsys, with_total):
    import hashlib
    import io
    from utils import model_setup

    model = b"GGUF" + b"x" * (3 * 1024 * 1024 - 4)
    monkeypatch.setenv("LLAMA_MODEL_PATH", "llm/model.gguf")
    monkeypatch.setenv("LLM_MODEL_URL", "https://example.com/model.gguf")
    monkeypatch.setenv("LLM_MODEL_SHA256", hashlib.sha256(model).hexdigest())
    response = io.BytesIO(model)
    response.headers = {"Content-Length": str(len(model))} if with_total else {}
    response.geturl = lambda: "https://example.com/model.gguf"
    monkeypatch.setattr(model_setup, "urlopen", Mock(return_value=response))
    monkeypatch.setattr(model_setup.time, "monotonic", Mock(side_effect=[0.0, 0.4, 1.1, 1.4]))

    path = model_setup.ensure_model(tmp_path, download=True)
    lines = capsys.readouterr().out.splitlines()
    progress = [line for line in lines if line.startswith("Model download:")]
    assert progress == (
        ["Model download: 0.0 MiB / 3.0 MiB (0.0%)", "Model download: 2.0 MiB / 3.0 MiB (66.7%)",
         "Model download: 3.0 MiB / 3.0 MiB (100.0%)"]
        if with_total else ["Model download: 0.0 MiB", "Model download: 2.0 MiB", "Model download: 3.0 MiB"]
    )
    assert lines[-2] == "Download finished. Verifying model file and SHA-256 checksum..."
    assert lines[-1] == f"Model file ready: {path}"
    assert path.read_bytes() == model


def test_model_download_rejects_incomplete_invalid_and_wrong_hash(monkeypatch, tmp_path, capsys):
    import io
    import pytest
    from utils import model_setup

    monkeypatch.setenv("LLAMA_MODEL_PATH", "llm/model.gguf")
    monkeypatch.setenv("LLM_MODEL_URL", "https://example.com/model.gguf")
    for body, length, checksum, error in (
        (b"GGUFpartial", "999", "", "Incomplete"),
        (b"<html>error</html>", None, "", "Not a GGUF"),
        (b"GGUFwrong", None, "0" * 64, "SHA-256 mismatch"),
    ):
        monkeypatch.setenv("LLM_MODEL_SHA256", checksum)
        response = io.BytesIO(body)
        response.headers = {"Content-Length": length} if length else {}
        response.geturl = lambda: "https://example.com/model.gguf"
        monkeypatch.setattr(model_setup, "urlopen", Mock(return_value=response))
        with pytest.raises(ValueError, match=error):
            model_setup.ensure_model(tmp_path, download=True)
        assert "Model file ready:" not in capsys.readouterr().out
        assert not (tmp_path / "llm/model.gguf").exists()
        assert not list((tmp_path / "llm").glob("*.part"))


def test_model_setup_requires_https_and_preserves_invalid_existing_model(monkeypatch, tmp_path):
    import pytest
    from utils import model_setup

    monkeypatch.setenv("LLAMA_MODEL_PATH", "model.gguf")
    monkeypatch.setenv("LLM_MODEL_SHA256", "")
    monkeypatch.setenv("LLM_MODEL_URL", "http://example.com/model.gguf")
    request = Mock()
    monkeypatch.setattr(model_setup, "urlopen", request)
    with pytest.raises(FileNotFoundError, match="Run --install"):
        model_setup.ensure_model(tmp_path, download=False)
    with pytest.raises(ValueError, match="HTTPS"):
        model_setup.ensure_model(tmp_path, download=True)
    path = tmp_path / "model.gguf"
    path.write_bytes(b"invalid customer model")
    with pytest.raises(ValueError, match="Not a GGUF"):
        model_setup.ensure_model(tmp_path, download=False)
    with pytest.raises(ValueError, match="HTTPS"):
        model_setup.ensure_model(tmp_path, download=True)
    assert path.read_bytes() == b"invalid customer model"
    request.assert_not_called()


@pytest.mark.parametrize("old_model", [b"invalid", b"GGUFwrong"])
@pytest.mark.parametrize("compiled", [False, True])
def test_invalid_existing_model_is_backed_up_after_verified_download(monkeypatch, tmp_path, capsys, old_model, compiled):
    import hashlib
    import io
    from utils import model_setup

    replacement = b"GGUFverified replacement"
    path = tmp_path / "model.gguf"
    path.write_bytes(old_model)
    monkeypatch.setenv("LLAMA_MODEL_PATH", str(path))
    monkeypatch.setenv("LLM_MODEL_URL", "https://example.com/model.gguf")
    digest = hashlib.sha256(replacement).hexdigest()
    if compiled:
        monkeypatch.setenv("GMAIL_AGENT_COMPILED", "1")
        monkeypatch.setattr(model_setup, "RELEASE_MODEL_SHA256", digest)
        monkeypatch.setenv("LLM_MODEL_SHA256", "0" * 64)
    else:
        monkeypatch.delenv("GMAIL_AGENT_COMPILED", raising=False)
        monkeypatch.setenv("LLM_MODEL_SHA256", digest)
    response = io.BytesIO(replacement)
    response.headers = {"Content-Length": str(len(replacement))}
    response.geturl = lambda: "https://example.com/model.gguf"
    request = Mock(return_value=response)
    monkeypatch.setattr(model_setup, "urlopen", request)

    assert model_setup.ensure_model(tmp_path, download=True) == path
    assert path.read_bytes() == replacement
    backups = list(tmp_path.glob("model.gguf.invalid-*.bak"))
    assert len(backups) == 1 and backups[0].read_bytes() == old_model
    assert str(backups[0]) in capsys.readouterr().out
    assert not list(tmp_path.glob("*.part"))
    model_setup.ensure_model(tmp_path, download=True)
    request.assert_called_once()


@pytest.mark.parametrize("failure", ["wrong-checksum", "no-checksum", "changed"])
def test_invalid_model_is_preserved_if_replacement_cannot_be_verified(monkeypatch, tmp_path, failure):
    import hashlib
    import io
    from utils import model_setup

    old_model = b"not-gguf" if failure == "no-checksum" else b"GGUFbad"
    replacement = b"GGUFreplacement"
    path = tmp_path / "model.gguf"
    path.write_bytes(old_model)
    monkeypatch.setenv("LLAMA_MODEL_PATH", str(path))
    monkeypatch.setenv("LLM_MODEL_URL", "https://example.com/model.gguf")
    checksum = "" if failure == "no-checksum" else hashlib.sha256(replacement).hexdigest()
    monkeypatch.setenv("LLM_MODEL_SHA256", checksum)

    def request(*args, **kwargs):
        body = b"GGUFincorrect" if failure == "wrong-checksum" else replacement
        if failure == "changed":
            path.write_bytes(b"GGUFchanged by another process")
        response = io.BytesIO(body)
        response.headers = {"Content-Length": str(len(body))}
        response.geturl = lambda: "https://example.com/model.gguf"
        return response

    monkeypatch.setattr(model_setup, "urlopen", request)
    error = RuntimeError if failure == "changed" else ValueError
    with pytest.raises(error):
        model_setup.ensure_model(tmp_path, download=True)
    assert path.read_bytes() == (b"GGUFchanged by another process" if failure == "changed" else old_model)
    assert not list(tmp_path.glob("model.gguf.invalid-*.bak"))
    assert not list(tmp_path.glob("*.part"))


def test_parallel_setup_downloads_model_once(monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    import hashlib
    import io
    import threading
    from utils import model_setup

    model = b"GGUFconcurrent model"
    monkeypatch.setenv("LLAMA_MODEL_PATH", "model.gguf")
    monkeypatch.setenv("LLM_MODEL_URL", "https://example.com/model.gguf")
    monkeypatch.setenv("LLM_MODEL_SHA256", hashlib.sha256(model).hexdigest())
    started, release = threading.Event(), threading.Event()

    def request(*args, **kwargs):
        started.set()
        assert release.wait(5)
        response = io.BytesIO(model)
        response.headers = {"Content-Length": str(len(model))}
        response.geturl = lambda: "https://example.com/model.gguf"
        return response

    download = Mock(side_effect=request)
    monkeypatch.setattr(model_setup, "urlopen", download)
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(model_setup.ensure_model, tmp_path, download=True)
        assert started.wait(5)
        second = executor.submit(model_setup.ensure_model, tmp_path, download=True)
        release.set()
        assert first.result() == second.result() == tmp_path / "model.gguf"
    assert (tmp_path / "model.gguf").read_bytes() == model
    download.assert_called_once()


def test_failed_model_replacement_keeps_original_and_backup(monkeypatch, tmp_path):
    import hashlib
    import io
    from utils import model_setup

    old_model, replacement = b"invalid model", b"GGUFreplacement"
    path = tmp_path / "model.gguf"
    path.write_bytes(old_model)
    monkeypatch.setenv("LLAMA_MODEL_PATH", str(path))
    monkeypatch.setenv("LLM_MODEL_URL", "https://example.com/model.gguf")
    monkeypatch.setenv("LLM_MODEL_SHA256", hashlib.sha256(replacement).hexdigest())
    response = io.BytesIO(replacement)
    response.headers = {"Content-Length": str(len(replacement))}
    response.geturl = lambda: "https://example.com/model.gguf"
    monkeypatch.setattr(model_setup, "urlopen", Mock(return_value=response))
    monkeypatch.setattr(model_setup.os, "replace", Mock(side_effect=OSError("replacement failed")))

    with pytest.raises(OSError, match="replacement failed"):
        model_setup.ensure_model(tmp_path, download=True)
    assert path.read_bytes() == old_model
    backups = list(tmp_path.glob("model.gguf.invalid-*.bak"))
    assert len(backups) == 1 and backups[0].read_bytes() == old_model
    assert not list(tmp_path.glob("*.part"))


def test_compiled_model_lock_checks_contents_even_with_overridden_checksum(monkeypatch, tmp_path):
    import hashlib
    import sys
    import pytest
    from llm.local_llama_client import LocalLLamaClient
    from utils import model_setup

    approved = b"GGUFapproved"
    replacement = b"GGUFdifferent"
    path = tmp_path / "model.gguf"
    path.write_bytes(approved)
    monkeypatch.setenv("GMAIL_AGENT_COMPILED", "1")
    monkeypatch.setenv("LLAMA_MODEL_PATH", str(path))
    monkeypatch.setattr(model_setup, "RELEASE_MODEL_SHA256", hashlib.sha256(approved).hexdigest())
    native = Mock()
    monkeypatch.setitem(sys.modules, "llama_cpp", SimpleNamespace(Llama=native))
    assert model_setup.ensure_model(tmp_path, download=False) == path
    assert LocalLLamaClient(SimpleNamespace(base_dir=tmp_path)).is_available()
    native.reset_mock()
    path.write_bytes(replacement)
    monkeypatch.setenv("LLM_MODEL_SHA256", hashlib.sha256(replacement).hexdigest())
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        model_setup.ensure_model(tmp_path, download=False)
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        LocalLLamaClient(SimpleNamespace(base_dir=tmp_path))
    native.assert_not_called()


def test_compiled_release_rejects_alternate_backend(monkeypatch):
    import pytest
    from utils.llm_utils import LLMClient

    monkeypatch.setenv("GMAIL_AGENT_COMPILED", "1")
    monkeypatch.setenv("LLM_BACKEND", "ollama")
    with pytest.raises(RuntimeError, match="approved local"):
        LLMClient(SimpleNamespace(llm_model="test"))


def test_model_verification_runs_native_inference_and_rejects_empty_output(monkeypatch, tmp_path):
    import sys
    import pytest
    from utils.model_setup import verify_model

    monkeypatch.setenv("LLAMA_MODEL_PATH", "llm/model.gguf")
    path = tmp_path / "llm/model.gguf"
    path.parent.mkdir()
    path.write_bytes(b"GGUFtest")
    native_model = Mock(return_value={"choices": [{"text": "Hello"}]})
    constructor = Mock(return_value=native_model)
    monkeypatch.setitem(sys.modules, "llama_cpp", SimpleNamespace(Llama=constructor))
    result = verify_model(tmp_path)
    assert result == {"status": "ok", "model_path": str(path), "response": "Hello"}
    assert constructor.call_args.kwargs["model_path"] == str(path)
    assert native_model.call_args.kwargs["max_tokens"] == 32
    native_model.close.assert_called_once()
    native_model.return_value = {"choices": [{"text": ""}]}
    with pytest.raises(RuntimeError, match="no text"):
        verify_model(tmp_path)
    constructor.side_effect = ValueError("invalid tensors")
    with pytest.raises(RuntimeError, match="could not load"):
        verify_model(tmp_path)


def test_install_failure_does_not_setup_vault_or_report_success(monkeypatch, tmp_path, capsys):
    import sys
    import pytest
    from utils import model_setup, secrets_vault

    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GMAIL_AGENT_CONFIG_FILE", str(tmp_path / ".env"))
    monkeypatch.setattr(release_main, "stage_prompts", Mock())
    monkeypatch.setattr(model_setup, "ensure_model", Mock(side_effect=ValueError("bad model")))
    vault = Mock()
    monkeypatch.setattr(secrets_vault, "setup_vault", vault)
    monkeypatch.setattr(sys, "argv", ["mailtiday", "--install"])
    with pytest.raises(SystemExit) as result:
        release_main.main()
    assert result.value.code == 1
    assert "bad model" in capsys.readouterr().err
    vault.assert_not_called()


@pytest.mark.parametrize(("without_google", "verification_fails"), [
    (False, None), (True, None), (False, "oauth"), (False, "resources"),
])
def test_build_creates_zip_with_setup_and_no_private_config(
    monkeypatch, tmp_path, signed_resources, oauth_client_file, without_google, verification_fails,
):
    from zipfile import ZipFile
    import ast
    from scripts import build_release

    output = tmp_path / "build"
    artifacts = tmp_path / "artifacts"
    smoke = Mock()
    verify = Mock()
    verify_resources = Mock()

    def compile_or_smoke(command, **kwargs):
        if "--verify-google-oauth" in command:
            verify(command[-1])
            if verification_fails == "oauth":
                raise build_release.subprocess.CalledProcessError(1, command)
            return
        if "--verify-embedded-resources" in command:
            verify_resources()
            if verification_fails == "resources":
                raise build_release.subprocess.CalledProcessError(1, command)
            return
        if "--smoke-test" in command:
            smoke()
            assert kwargs["env"]["GMAIL_AGENT_DATA_DIR"] == kwargs["cwd"]
            return
        staged = kwargs["cwd"]
        assert staged != build_release.ROOT
        assert command[-1] == str(staged / "release_main.py")
        assert (staged / "utils" / "_x9.py").is_file()
        assert not (staged / "utils" / "license.py").exists()
        assert not (staged / "google-oauth-client.json").exists()
        assert not any(option.endswith("=google-oauth-client.json") for option in command)
        embedded_module = staged / "gmail" / "_embedded_oauth.py"
        embedded = ast.literal_eval(ast.parse(embedded_module.read_text()).body[0].value)
        if without_google:
            assert embedded is None
        else:
            assert json.loads(embedded) == json.loads(oauth_client_file.read_text())
        assert "--mode=onefile" in command
        assert (staged / "resources.bundle").read_bytes() == signed_resources[1].read_bytes()
        assert kwargs["env"]["PYTHONPATH"].split(build_release.os.pathsep)[0] == str(staged)
        executable = "mailtiday.exe" if build_release.sys.platform == "win32" else "mailtiday"
        compiler_output = output / "nuitka-work"
        compiler_output.mkdir()
        (compiler_output / executable).write_bytes(b"native executable")
        (compiler_output / "release_main.dist").mkdir()

    monkeypatch.setattr(build_release.subprocess, "run", compile_or_smoke)
    _, bundle, _ = signed_resources
    args = ["--output-dir", str(output), "--artifact-dir", str(artifacts), "--resource-bundle", str(bundle)]
    args += ["--without-google-oauth"] if without_google else ["--oauth-client", str(oauth_client_file)]
    if verification_fails:
        with pytest.raises(build_release.subprocess.CalledProcessError):
            build_release.main(args)
        verify.assert_called_once_with("enabled")
        assert verify_resources.called == (verification_fails == "resources")
        smoke.assert_not_called()
        assert not artifacts.exists()
        return
    build_release.main(args)
    smoke.assert_called_once()
    verify.assert_called_once_with("disabled" if without_google else "enabled")
    verify_resources.assert_called_once()
    archives = list(artifacts.glob("*.zip"))
    assert len(archives) == 1
    with ZipFile(archives[0]) as archive:
        assert set(build_release.SETUP_NAMES).issubset(archive.namelist())
        assert ".env.example" in archive.namelist()
        assert archive.read("USER_INSTALL.md") == (build_release.ROOT / "USER_INSTALL.md").read_bytes()
        assert "INSTALL.md" not in archive.namelist()
        assert "README.md" not in archive.namelist()
        assert "resources.bundle" not in archive.namelist()
        assert "free.lic" not in archive.namelist()
        assert "google-oauth-client.json" not in archive.namelist()
        assert "config.env" not in archive.namelist()
        assert ".env" not in archive.namelist()
    assert archives[0].with_name(archives[0].name + ".sha256").is_file()


def test_build_rejects_missing_oauth_before_compiling(monkeypatch, tmp_path, signed_resources):
    from scripts import build_release

    print("TEST: Release build without valid issuer-signed static Free.")
    print("EXPECTED: No compilation or artifact creation, and no infrastructure issuance call.")
    _, bundle, _ = signed_resources
    compile_ = Mock()
    monkeypatch.setattr(build_release.subprocess, "run", compile_)
    args = ["--output-dir", str(tmp_path / "output"), "--resource-bundle", str(bundle)]
    with pytest.raises(SystemExit):
        build_release.main(args)
    compile_.assert_not_called()
    assert not (tmp_path / "output").exists()
    print("RESULT: PASS - invalid build inputs cannot reach compilation or release publication.")


def test_build_rejects_oauth_without_secret(monkeypatch, tmp_path, signed_resources, oauth_client_file):
    from scripts import build_release

    document = json.loads(oauth_client_file.read_text())
    del document["installed"]["client_secret"]
    oauth_client_file.write_text(json.dumps(document))
    compile_ = Mock()
    monkeypatch.setattr(build_release.subprocess, "run", compile_)
    with pytest.raises(SystemExit):
        build_release.main([
            "--output-dir", str(tmp_path / "output"),
            "--resource-bundle", str(signed_resources[1]),
            "--oauth-client", str(oauth_client_file),
        ])
    compile_.assert_not_called()
    assert not (tmp_path / "output").exists()


def test_non_google_distribution_requires_explicit_audit_option(monkeypatch, tmp_path, capsys):
    from scripts import build_release

    distribution = tmp_path / "distribution"
    distribution.mkdir()
    executable = "mailtiday.exe" if build_release.sys.platform == "win32" else "mailtiday"
    for name in (executable, *build_release.DOCUMENT_NAMES, *build_release.SETUP_NAMES):
        (distribution / name).write_bytes(b"test")
    def verify(command, *, check):
        if "--verify-google-oauth" in command and command[-1] != "disabled":
            raise build_release.subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(build_release.subprocess, "run", verify)
    with pytest.raises(SystemExit):
        build_release.main(["--audit-dir", str(distribution)])
    assert "--verify-google-oauth" in capsys.readouterr().err
    build_release.main(["--audit-dir", str(distribution), "--without-google-oauth"])
    assert executable in capsys.readouterr().out


@pytest.mark.parametrize("private_fields", [False, True])
def test_build_rejects_missing_or_private_oauth_before_compiling(
    monkeypatch, tmp_path, signed_resources, oauth_client_file, private_fields,
):
    import json
    from scripts import build_release
    from gmail.account_auth import AccountAuthError

    print("TEST: Release build without valid public Google Desktop client metadata.")
    print("EXPECTED: Missing configuration or included user tokens stop before compilation/artifact creation.")
    _, bundle, _ = signed_resources
    compile_ = Mock()
    monkeypatch.setattr(build_release.subprocess, "run", compile_)
    args = [
        "--output-dir", str(tmp_path / "output"), "--resource-bundle", str(bundle),
    ]
    if private_fields:
        document = json.loads(oauth_client_file.read_text())
        document["installed"]["refresh_token"] = "synthetic-private-token"
        oauth_client_file.write_text(json.dumps(document))
        with pytest.raises(AccountAuthError):
            build_release.main([*args, "--oauth-client", str(oauth_client_file)])
    else:
        with pytest.raises(SystemExit):
            build_release.main(args)
    compile_.assert_not_called()
    assert not (tmp_path / "output").exists()
    print("RESULT: PASS - no unusable or token-contaminated client configuration reaches the native builder.")


def test_mcp_release_startup_keeps_vault_diagnostics_off_protocol_stdout(monkeypatch, tmp_path, capsys):
    import sys
    from mcp_servers import gmail_server

    print("TEST: A compiled MCP launch emits a vault diagnostic during trial-state access.")
    print("EXPECTED: Only protocol output reaches stdout; diagnostics go to stderr.")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GMAIL_AGENT_COMPILED", "1")
    monkeypatch.setattr(release_main, "configure_runtime", lambda **kwargs: tmp_path)
    monkeypatch.setattr(release_main, "stage_prompts", Mock())
    monkeypatch.setattr(release_main, "validate_release_resources", Mock())
    trial = License(False, "trial", "", trial_valid=True, local_trial=True)

    def get_license():
        print("vault diagnostic")
        return trial

    monkeypatch.setattr(licensing, "get_license", get_license)
    monkeypatch.setattr(gmail_server, "main", lambda args: print("protocol-only"))
    monkeypatch.setattr(sys, "argv", ["mailtiday", "--mcp-server", "--backend", "fake"])
    capsys.readouterr()
    release_main.main()
    captured = capsys.readouterr()
    assert captured.out == "protocol-only\n"
    assert "vault diagnostic" in captured.err
    print("RESULT: PASS - trial initialization cannot corrupt MCP protocol stdout.")


def test_install_sets_up_user_environment_before_vault(monkeypatch, tmp_path, capsys):
    import sys
    from utils import model_setup, secrets_vault

    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GMAIL_AGENT_CONFIG_FILE", str(tmp_path / ".env"))
    stage = Mock()
    monkeypatch.setattr(release_main, "stage_prompts", stage)
    ensure = Mock(return_value=tmp_path / "llm/model.gguf")
    monkeypatch.setattr(model_setup, "ensure_model", ensure)
    verify = Mock(return_value={"status": "ok"})
    monkeypatch.setattr(model_setup, "verify_model", verify)

    def setup_vault(*, install=False):
        assert install
        assert (tmp_path / ".env").is_file()
        assert all((tmp_path / name).is_dir() for name in ("data", "cache", "logs", "llm"))
        stage.assert_called_once_with(tmp_path)
        ensure.assert_called_once_with(tmp_path, download=True)
        verify.assert_called_once_with(tmp_path)

    monkeypatch.setattr(secrets_vault, "setup_vault", setup_vault)
    monkeypatch.setattr(sys, "argv", ["mailtiday", "--install"])
    release_main.main()
    assert "Installation complete" in capsys.readouterr().out


def test_unix_setup_launcher_handles_spaces_and_stops_on_failure(tmp_path):
    import subprocess
    import sys
    from pathlib import Path
    import pytest

    if sys.platform == "win32":
        pytest.skip("Unix setup launcher")
    directory = tmp_path / "release with spaces"
    directory.mkdir()
    script = directory / "setup.sh"
    script.write_bytes((Path(release_main.__file__).parent / "release/setup.sh").read_bytes())
    executable = directory / "mailtiday"
    executable.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$1" >> "$(dirname "$0")/calls"\nexit 0\n',
        encoding="utf-8",
    )
    subprocess.run(["sh", str(script)], cwd=tmp_path, check=True)
    assert (directory / "calls").read_text().splitlines() == [
        "--smoke-test", "--install", "--setup-license",
    ]
    (directory / "calls").unlink()
    executable.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$1" >> "$(dirname "$0")/calls"\nexit 7\n',
        encoding="utf-8",
    )
    result = subprocess.run(["sh", str(script)], cwd=tmp_path, check=False)
    assert result.returncode == 7
    assert (directory / "calls").read_text().splitlines() == ["--smoke-test"]