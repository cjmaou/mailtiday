import json
import sys
from datetime import datetime, timedelta, timezone
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock
from urllib.error import URLError

from utils import license as licensing
from utils import trial_state, trial_usage, update_check


def test_install_setup_uses_browser_without_asking_for_password(monkeypatch, tmp_path):
    from gmail import account_auth
    from utils import profile_lifecycle, secrets_vault

    calls = []
    monkeypatch.setattr(secrets_vault, "_KEYRING_AVAILABLE", True)
    monkeypatch.setattr(secrets_vault, "_ensure_usable_backend", lambda: True)
    monkeypatch.setattr(secrets_vault, "_backend_name", lambda: "test")
    monkeypatch.setattr(secrets_vault, "_load_vault_blob", lambda **kwargs: {})
    monkeypatch.setattr(profile_lifecycle, "ensure_profile_access", lambda _: None)
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("GMAIL_EMAIL", raising=False)
    monkeypatch.setattr(account_auth, "AccountAuthStore", lambda: SimpleNamespace(accounts=lambda: []))
    monkeypatch.setattr(account_auth, "setup_account", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setattr("builtins.input", lambda _: (_ for _ in ()).throw(AssertionError("unexpected prompt")))
    secrets_vault.setup_vault(install=True)
    assert calls == [{"method": "oauth"}]


def test_trial_expiry_and_reinstall_preserve_data(monkeypatch, tmp_path):
    root = tmp_path / "profile"
    now = [datetime(2026, 12, 20, tzinfo=timezone.utc)]
    stored = {}
    keyring = SimpleNamespace(
        get_password=lambda service, account: stored.get((service, account)),
        set_password=lambda service, account, value: stored.__setitem__((service, account), value),
    )
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(root))
    monkeypatch.setattr(licensing, "current_device_id", lambda: "DEV-TEST")
    monkeypatch.setattr(trial_usage, "_keyring", lambda: keyring)
    monkeypatch.setattr(trial_state, "_utc_now", lambda: now[0])
    monkeypatch.setattr(trial_state, "_trial_dir", lambda: tmp_path / "device-trial")
    monkeypatch.setattr(licensing, "load_license", lambda: licensing._trial("no Pro"))

    active = licensing.get_license()
    assert active.processing_allowed and active.trial_valid
    assert active.max_accounts is None and active.daily_email_limit is None
    assert active.features == licensing.PAID_FEATURES
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path / "reinstalled-profile"))
    assert licensing.get_license().trial_ends_utc == active.trial_ends_utc
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(root))
    root.mkdir()
    sentinel = root / "data"
    sentinel.write_text("preserved")
    now[0] += timedelta(days=30)
    expired = licensing.get_license()
    assert not expired.processing_allowed
    assert "ended" in expired.reason
    assert sentinel.read_text() == "preserved"

    (tmp_path / "device-trial" / "DEV-TEST.json").unlink()
    assert not licensing.get_license().processing_allowed
    assert "missing" in licensing.get_license().reason


def test_eligible_pro_bypasses_missing_trial_storage(monkeypatch):
    pro = licensing.License(licensed=True, edition="pro", reason="", max_accounts=None)
    monkeypatch.setattr(licensing, "load_license", lambda: pro)
    monkeypatch.setattr(trial_state, "local_trial", lambda: (_ for _ in ()).throw(AssertionError()))
    assert licensing.get_license() is pro


def test_updates_notify_once_and_explain_coverage(monkeypatch, tmp_path):
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(update_check, "_metadata", lambda: {
        "version": "2.0.0", "release_date": "2027-01-01", "eol_major_versions": [1],
    })
    monkeypatch.setattr(update_check, "load_license", lambda: licensing.License(
        licensed=True, edition="pro", reason="", major_versions=frozenset({1}),
    ))
    notices = []
    monkeypatch.setattr(update_check, "_notify", lambda text: notices.append(text) or True)
    update_check.check_updates()
    update_check.check_updates()
    assert len(notices) == 2
    assert "license may be required" in notices[0]
    assert "No further updates" in notices[1]
    state = json.loads((tmp_path / "update-state.json").read_text())
    assert state["notified_version"] == "2.0.0"


def test_undelivered_notice_retries_without_network(monkeypatch, tmp_path):
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(update_check, "_metadata", lambda: {
        "version": "1.1.0", "release_date": "2026-12-20",
    })
    monkeypatch.setattr(update_check, "load_license", lambda: licensing._trial(""))
    monkeypatch.setattr(update_check, "_notify", lambda _: False)
    update_check.check_updates()
    monkeypatch.setattr(update_check, "_metadata", lambda: (_ for _ in ()).throw(AssertionError()))
    delivered = []
    monkeypatch.setattr(update_check, "_notify", lambda text: delivered.append(text) or True)
    update_check.check_updates()
    assert len(delivered) == 1


def test_failed_update_check_retries_without_blocking_startup(monkeypatch, tmp_path):
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    calls = []

    def offline():
        calls.append(True)
        raise URLError("offline")

    monkeypatch.setattr(update_check, "_metadata", offline)
    update_check.check_updates()
    update_check.check_updates()
    assert len(calls) == 1
    state = json.loads((tmp_path / "update-state.json").read_text())
    assert "last_success" not in state


def test_eol_fallback_does_not_discard_pending_toast(monkeypatch, tmp_path):
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(update_check, "_metadata", lambda: {
        "version": "1.0.0", "release_date": "2026-12-20", "eol_major_versions": [1],
    })
    monkeypatch.setattr(update_check, "_notify", lambda _: False)
    events = []
    monkeypatch.setattr(update_check, "_log_windows_eol", lambda text: events.append(text) or True)
    update_check.check_updates()
    update_check.check_updates()
    assert len(events) == 1
    state = json.loads((tmp_path / "update-state.json").read_text())
    assert state["eol_event_logged_major"] == 1
    assert "eol_notified_major" not in state


def test_update_helper_uses_installed_profile(monkeypatch, tmp_path):
    import release_main

    profile = tmp_path / "profile with spaces"
    license_path = tmp_path / "license with spaces.lic"
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", "previous")
    monkeypatch.setenv("GMAIL_LICENSE_FILE", "previous")
    monkeypatch.setattr(sys, "argv", [
        "mailtiday", "--check-updates", "--update-data-dir", str(profile),
        "--update-license-file", str(license_path),
    ])
    configured = []
    monkeypatch.setattr(release_main, "configure_runtime", lambda **kwargs: configured.append(
        (release_main.os.environ["GMAIL_AGENT_DATA_DIR"], release_main.os.environ["GMAIL_LICENSE_FILE"])
    ) or profile)
    check = Mock()
    monkeypatch.setattr(update_check, "check_updates", check)
    release_main.main()
    assert configured == [(str(profile), str(license_path))]
    check.assert_called_once()


def test_windows_notification_registration_creates_shortcut_and_task(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    persistence, properties, link = Mock(), Mock(), Mock()
    link.QueryInterface.side_effect = lambda value: persistence if value == "persist" else properties
    pythoncom = ModuleType("pythoncom")
    pythoncom.CoCreateInstance = Mock(return_value=link)
    pythoncom.CLSCTX_INPROC_SERVER = 1
    pythoncom.IID_IPersistFile = "persist"
    pythoncom.VT_LPWSTR = 31
    client = ModuleType("win32com.client")
    scheduler, root, task = Mock(), Mock(), Mock()
    client.Dispatch = Mock(return_value=scheduler)
    scheduler.GetFolder.return_value = root
    scheduler.NewTask.return_value = task
    shell = ModuleType("win32com.shell")
    shell.shell = SimpleNamespace(CLSID_ShellLink="class", IID_IShellLink="link")
    shell.pscon = SimpleNamespace(PKEY_AppUserModel_ID="app-id")
    shell.propsys = SimpleNamespace(IID_IPropertyStore="properties", PROPVARIANTType=lambda value, _: value)
    win32com = ModuleType("win32com")
    win32com.client = client
    win32com.shell = shell
    for name, module in (("pythoncom", pythoncom), ("win32com", win32com),
                         ("win32com.client", client), ("win32com.shell", shell)):
        monkeypatch.setitem(sys.modules, name, module)

    update_check.register_windows_user_task("C:\\MailTiday\\mailtiday.exe", "--check-updates")
    properties.SetValue.assert_called_once_with("app-id", "MailTiday")
    persistence.Save.assert_called_once()
    assert task.Principal.LogonType == 3
    assert task.Actions.Create.return_value.Arguments == "--check-updates"
    root.RegisterTaskDefinition.assert_called_once()
