from types import SimpleNamespace
from unittest.mock import Mock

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


def test_signed_trial_validation_and_device_binding(monkeypatch, tmp_path):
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
    assert valid.trial_valid and not valid.licensed
    assert valid.trial_until == date(2026, 12, 28)
    wrong = licensing.evaluate_token(token, public_key_hex=public_key, expected_device_id="DEV-OTHER")
    assert not wrong.trial_valid and "device" in wrong.reason


def test_trial_reserves_before_processing_and_missing_state_blocks(monkeypatch, tmp_path):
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
    assert trial_usage.remaining_trial_emails(trial) == 40
    selected = fetch({"max_results": 50, "override": 60})["raw_messages"]
    assert len(selected) == 40
    assert trial_usage.remaining_trial_emails(trial) == 0
    assert fetch({"max_results": 50})["raw_messages"] == []
    (tmp_path / "trial-activation" / "T-123").unlink()
    with pytest.raises(licensing.LicenseError, match="missing"):
        fetch({"max_results": 50})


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


def test_seller_trial_issuance_and_recovery(monkeypatch, tmp_path):
    import pytest
    from datetime import date
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from scripts import license_tool

    private_key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(license_tool, "load_private_key", lambda directory: private_key)
    device_id = "DEV-" + "A" * 20
    args = SimpleNamespace(email="customer@example.com", device_id=device_id,
                           start="2026-11-28", out=tmp_path / "first.lic",
                           key_dir=tmp_path, recovery=False)
    license_tool.cmd_issue_trial(args)
    public_key = private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw,
    ).hex()
    trial = licensing.evaluate_token(
        licensing._read_token(args.out), public_key_hex=public_key, expected_device_id=device_id,
    )
    assert trial.trial_valid and trial.trial_until == date(2026, 12, 28)
    with pytest.raises(SystemExit, match="already issued"):
        license_tool.cmd_issue_trial(args)
    args.recovery = True
    args.start = None
    args.out = tmp_path / "recovery.lic"
    license_tool.cmd_issue_trial(args)
    recovery = licensing.evaluate_token(
        licensing._read_token(args.out), public_key_hex=public_key, expected_device_id=device_id,
    )
    assert recovery.trial_until == trial.trial_until
    assert recovery.trial_initial_used == 50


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


def test_trial_account_cap_ignores_environment_tier(monkeypatch):
    from gmail import imap_client

    monkeypatch.setenv("LICENSE_TIER", "enterprise")
    monkeypatch.setattr(imap_client, "get_license", lambda: License(False, "trial", "test"))
    monkeypatch.setattr(imap_client, "get_secret", lambda name, default="": {
        "GMAIL_EMAIL": "first@example.com,second@example.com",
        "GMAIL_APP_PASSWORD": "first-password,second-password",
    }.get(name, default))
    assert [item["email"] for item in imap_client.get_all_imap_credentials()] == ["first@example.com"]


def test_release_runtime_uses_writable_user_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path / "user"))
    monkeypatch.delenv("GMAIL_AGENT_CONFIG_FILE", raising=False)
    monkeypatch.delenv("LLM_BACKEND", raising=False)
    assert release_main.configure_runtime() == tmp_path / "user"
    import os
    assert os.environ["GMAIL_AGENT_CONFIG_FILE"] == str(tmp_path / "user" / "config.env")
    assert os.environ["LLM_BACKEND"] == "local"


def test_prompt_staging_does_not_replace_customer_files(monkeypatch, tmp_path):
    monkeypatch.setattr(release_main, "__file__", str(tmp_path / "release_main.py"))
    resources = tmp_path / "resources" / "config"
    resources.mkdir(parents=True)
    (resources / "categories.enc").write_bytes(b"packaged")
    data_dir = tmp_path / "user"
    release_main.stage_prompts(data_dir)
    target = data_dir / "config" / "categories.enc"
    assert target.read_bytes() == b"packaged"
    target.write_bytes(b"customer")
    release_main.stage_prompts(data_dir)
    assert target.read_bytes() == b"customer"


def test_external_bundle_staging_and_explicit_update(monkeypatch, tmp_path, capsys):
    import sys
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    import utils.resource_bundle as resource_bundle

    signing_key = Ed25519PrivateKey.generate()
    public_key_hex = signing_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw,
    ).hex()
    monkeypatch.setattr(resource_bundle, "_public_key_hex", lambda: public_key_hex)

    release_dir = tmp_path / "release"
    release_dir.mkdir()
    monkeypatch.setattr(release_main, "__file__", str(release_dir / "mailtiday"))
    source = tmp_path / "source"
    source.mkdir()
    packaged = Fernet(Fernet.generate_key()).encrypt(b"categories")
    (source / "categories.enc").write_bytes(packaged)
    bundle = release_dir / "resources.bundle"
    resource_bundle.build_resource_bundle(source, bundle, "2026.11.09.1", signing_key, ["categories.enc"])

    data_dir = tmp_path / "user"
    config_dir = data_dir / "config"
    config_dir.mkdir(parents=True)
    (config_dir / "categories.enc").write_bytes(b"customer-version")
    release_main.stage_prompts(data_dir)
    assert (config_dir / "categories.enc").read_bytes() == b"customer-version"

    update_bundle = tmp_path / "update.bundle"
    updated = Fernet(Fernet.generate_key()).encrypt(b"updated categories")
    (source / "categories.enc").write_bytes(updated)
    resource_bundle.build_resource_bundle(source, update_bundle, "2026.11.09.2", signing_key, ["categories.enc"])
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(data_dir))
    monkeypatch.setattr(sys, "argv", ["mailtiday", "--install-resource-bundle", str(update_bundle)])
    release_main.main()

    assert (config_dir / "categories.enc").read_bytes() == updated
    assert "Installed resource bundle 2026.11.09.2" in capsys.readouterr().out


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


def test_build_command_only_includes_allowlisted_resources(tmp_path):
    from scripts.build_release import build_command, RESOURCE_NAMES, DOCUMENT_NAMES

    command = build_command(tmp_path, 2)
    data_options = [option for option in command if option.startswith("--include-data-files=")]
    assert len(data_options) == len(DOCUMENT_NAMES)
    assert not any("config.env" in option or "license.lic" in option or "/secret/" in option for option in command)
    assert not any("/config/" in option for option in data_options)
    assert "--include-package=llama_cpp" in command
    assert "--include-package=mcp_servers" in command
    assert not any("llama.nuitka-package.config.yml" in option for option in command)
    assert "--lto=yes" in command
    assert "--python-flag=no_docstrings" in command
    assert any(option in command for option in ("--output-filename=mailtiday", "--output-filename=mailtiday.exe"))
    assert any(option.endswith("=README.md") for option in data_options)
    assert not any("=docs/" in option or "=doc/" in option for option in data_options)
    assert "--nofollow-import-to=tests,testcase,pytest,scripts,secret,doc,docs" in command
    assert not any("readme-agent.txt" in option for option in data_options)


def test_release_audit_rejects_sensitive_files(tmp_path):
    import pytest
    from scripts.build_release import audit_distribution

    (tmp_path / "config.env").write_text("private", encoding="utf-8")
    with pytest.raises(RuntimeError, match="config.env"):
        audit_distribution(tmp_path)


def test_release_audit_allows_encrypted_resources_and_binary(tmp_path):
    from scripts.build_release import audit_distribution

    (tmp_path / "mailtiday").write_bytes(b"executable")
    (tmp_path / "categories.enc").write_bytes(b"encrypted")
    audit_distribution(tmp_path)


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


def test_release_audit_cli_prints_actual_inventory(tmp_path, capsys):
    import json
    from scripts.build_release import main
    import sys

    for name in ("mailtiday.exe" if sys.platform == "win32" else "mailtiday",
                 "README.md", "resources.bundle"):
        (tmp_path / name).write_bytes(b"file")
    main(["--audit-dir", str(tmp_path)])
    assert json.loads(capsys.readouterr().out)["file_count"] == 3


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
    params = mcp_gmail_client.default_server_params()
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