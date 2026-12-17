import json
import stat
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from utils import license as licensing
from utils import trial_state, trial_usage


@pytest.fixture
def profile(monkeypatch, tmp_path):
    root = tmp_path / "install"
    root.mkdir()
    data = tmp_path / "profile"
    now = [datetime.now(timezone.utc)]
    keys = {edition: Ed25519PrivateKey.generate() for edition in ("free", "pro")}
    vault = {}
    keyring = SimpleNamespace(
        get_password=lambda service, account: vault.get((service, account)),
        set_password=lambda service, account, value: vault.__setitem__((service, account), value),
    )
    monkeypatch.setattr(licensing, "PROJECT_ROOT", root)
    monkeypatch.setattr(licensing, "_cached", None)
    monkeypatch.setattr(licensing, "_legacy_pro_public_key_hexes", lambda: ())
    for edition, attribute in (("free", "_free_public_key_hex"), ("pro", "_public_key_hex")):
        public = keys[edition].public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw,
        ).hex()
        monkeypatch.setattr(licensing, attribute, lambda value=public: value)
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(data))
    monkeypatch.setenv("GMAIL_AGENT_COMPILED", "1")
    monkeypatch.delenv("GMAIL_LICENSE_FILE", raising=False)
    monkeypatch.setattr(trial_usage, "_keyring", lambda: keyring)
    monkeypatch.setattr(trial_state, "_utc_now", lambda: now[0])

    class ClockDate(date):
        @classmethod
        def today(cls):
            return now[0].date()

    monkeypatch.setattr(licensing, "date", ClockDate)
    monkeypatch.setattr(trial_usage, "date", ClockDate)
    monkeypatch.setattr(trial_state, "date", ClockDate)
    monkeypatch.setattr(licensing, "current_device_id", lambda: "DEV-TEST")

    def token(edition="free", *, signer=None, **claims):
        payload = {
            "v": 1, "edition": edition, "lic": "TEST-" + edition,
            "email": "test@example.invalid", "major_versions": [1],
        }
        if edition == "pro":
            payload["updates_until"] = "2099-12-31"
        payload.update(claims)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        signature = keys[signer or ("free" if edition == "trial" else edition)].sign(raw)
        return licensing.b64e(raw) + "." + licensing.b64e(signature)

    (root / "free.lic").write_text(token(), encoding="utf-8")
    return SimpleNamespace(root=root, data=data, now=now, vault=vault, token=token)


def test_trial_initialization_and_exact_live_expiry(profile):
    print("TEST: First launch, second launch, and the exact 30-day UTC boundary.")
    print("EXPECTED: Unlimited Pro trial, stable first-run time, then capped Free without restart.")
    first = licensing.get_license()
    assert first.display_name == "Free (30-day trial)"
    assert first.max_accounts is None and first.daily_email_limit is None
    assert first.features == licensing.PAID_FEATURES
    assert first.trial_days_remaining == 30
    path = profile.data / ".trial_state"
    initial = json.loads(path.read_text())
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert "hmac" in initial and "first_run_utc" in initial
    assert not any(secret in path.read_text() for secret in profile.vault.values())
    profile.now[0] += timedelta(hours=1)
    licensing.get_license()
    second = json.loads(path.read_text())
    assert second["first_run_utc"] == initial["first_run_utc"]
    assert second["last_seen_utc"] > initial["last_seen_utc"]
    profile.now[0] = datetime.fromisoformat(initial["first_run_utc"]) + timedelta(days=30, microseconds=-1)
    assert licensing.get_license().allows("receipts")
    profile.now[0] += timedelta(microseconds=1)
    expired = licensing.get_license()
    assert expired.display_name == "Free" and expired.processing_allowed
    assert expired.free_valid and not expired.trial_valid
    assert expired.max_accounts == 1 and expired.daily_email_limit == 50
    assert not expired.allows("receipts") and not expired.allows("reports")
    profile.now[0] -= timedelta(minutes=5)
    assert not licensing.get_license().trial_valid
    print("RESULT: PASS - expiry is enforced at exactly 30 days without a cache reset.")


def test_clock_tolerance_cannot_accumulate_and_rollback_stays_capped(profile):
    print("TEST: Repeated small UTC corrections followed by clock restoration.")
    print("EXPECTED: Five minutes is tolerated; cumulative rollback beyond it permanently ends trial.")
    licensing.get_license()
    original = profile.now[0]
    profile.now[0] -= timedelta(minutes=5)
    assert licensing.get_license().local_trial
    assert licensing.get_license().trial_days_remaining == 30
    state = json.loads((profile.data / ".trial_state").read_text())
    assert datetime.fromisoformat(state["last_seen_utc"]) == original
    profile.now[0] -= timedelta(microseconds=1)
    assert not licensing.get_license().trial_valid
    profile.now[0] = original + timedelta(hours=1)
    assert not licensing.get_license().trial_valid
    assert trial_usage.reserve_trial_emails(licensing.get_license(), 10) == 10
    print("RESULT: PASS - rollback does not reduce last-seen time or disable usable capped Free.")


@pytest.mark.parametrize("damage", ["tamper", "delete-state", "delete-key", "invalid-json"])
def test_trial_damage_never_awards_a_new_trial_and_free_still_processes(profile, damage):
    print(f"TEST: {damage} after trial activation.")
    print("EXPECTED: No replacement trial; Free quota and unrelated user data remain usable.")
    licensing.get_license()
    path = profile.data / ".trial_state"
    memory = profile.data / "memory-sentinel"
    memory.write_bytes(b"keep learning data")
    if damage == "delete-state":
        path.unlink()
    elif damage == "delete-key":
        profile.vault.clear()
    elif damage == "invalid-json":
        path.write_text("{invalid")
    else:
        document = json.loads(path.read_text())
        document["first_run_utc"] = profile.now[0].replace(year=2025).isoformat()
        path.write_text(json.dumps(document))
    damaged = path.read_bytes() if path.exists() else None
    free = licensing.get_license()
    assert free.free_valid and not free.trial_valid and free.reason
    assert trial_usage.reserve_trial_emails(free, 10) == 10
    assert trial_usage.remaining_trial_emails(free) == 40
    assert (path.read_bytes() if path.exists() else None) == damaged
    assert memory.read_bytes() == b"keep learning data"
    print("RESULT: PASS - damaged state is preserved, no extra trial is granted, and Free can process.")


def test_unavailable_keyring_fails_capped_but_valid_pro_never_needs_it(profile, monkeypatch):
    print("TEST: Protected keyring unavailable, then installation of eligible Pro.")
    print("EXPECTED: Free UI remains available; processing explains storage failure; Pro bypasses the keyring.")
    unavailable = Mock(side_effect=licensing.LicenseError("Unlock the protected keyring"))
    monkeypatch.setattr(trial_usage, "_keyring", unavailable)
    free = licensing.get_license()
    assert free.processing_allowed and free.free_valid and not free.trial_valid
    with pytest.raises(licensing.LicenseError, match="Unlock"):
        trial_usage.remaining_trial_emails(free)
    profile.data.mkdir(exist_ok=True)
    (profile.data / "pro.lic").write_text(profile.token("pro"))
    unavailable.reset_mock()
    assert licensing.get_license().licensed
    unavailable.assert_not_called()
    print("RESULT: PASS - storage errors are explicit, and valid Pro is independent of trial storage.")


def test_free_quota_is_atomic_and_does_not_reset_on_clock_rollback(profile):
    print("TEST: Concurrent Free reservations, next-day rollover and deleted usage state.")
    print("EXPECTED: Exactly 50 slots/day, no rollback refill, and no silent recovery reset.")
    licensing.get_license()
    profile.now[0] += timedelta(days=31)
    free = licensing.get_license()
    with ThreadPoolExecutor(max_workers=8) as pool:
        reservations = list(pool.map(lambda _: trial_usage.reserve_trial_emails(free, 10), range(8)))
    assert sum(reservations) == 50
    today = profile.now[0].date()
    assert trial_usage.remaining_trial_emails(free, today=today - timedelta(days=1)) == 0
    assert trial_usage.reserve_trial_emails(free, 3, today=today + timedelta(days=1)) == 3
    assert trial_usage.remaining_trial_emails(free, today=today) == 47
    profile.vault.clear()
    with pytest.raises(licensing.LicenseError, match="quota.*missing"):
        trial_usage.remaining_trial_emails(free)
    print("RESULT: PASS - concurrent callers cannot over-reserve or refill deleted/rolled-back usage.")


def test_static_free_contract_and_edition_key_separation(profile):
    print("TEST: Static Free signatures, unsupported major versions and personalized claims.")
    print("EXPECTED: Only reusable Free tokens signed by the Free issuer are accepted.")
    assert licensing.load_free_license().free_valid
    for claims in ({"device_id": "DEV-TEST"}, {"trial_start": "2026-01-01"}, {"major_versions": [2]}):
        assert not licensing.evaluate_token(profile.token(**claims)).free_valid
    assert not licensing.evaluate_token(profile.token(signer="pro")).free_valid
    assert not licensing.evaluate_token(profile.token("pro", signer="free")).licensed
    with pytest.raises(licensing.LicenseError, match="edition must be free"):
        paid = profile.root / "paid.lic"
        paid.write_text(profile.token("pro"))
        licensing.load_free_license(paid)
    print("RESULT: PASS - Pro and Free signatures/claims are not interchangeable.")


def test_explicit_free_license_path_uses_verified_token(profile, monkeypatch):
    print("TEST: Select signed Free through GMAIL_LICENSE_FILE outside the default bundle path.")
    print("EXPECTED: The verified explicit token starts the local trial without a competing fallback file.")
    source = profile.root / "explicit-free.lic"
    source.write_bytes((profile.root / "free.lic").read_bytes())
    (profile.root / "free.lic").unlink()
    monkeypatch.setenv("GMAIL_LICENSE_FILE", str(source))
    assert licensing.get_license().local_trial
    print("RESULT: PASS - the existing explicit license-path override also works for Free.")


def test_pro_installation_precedence_and_legacy_compatibility(profile):
    import release_main
    print("TEST: Install new Pro while preserving an older license and learning data.")
    print("EXPECTED: pro.lic wins; the legacy token remains readable if the new file is absent.")
    licensing.get_license()
    old = profile.data / "license.lic"
    old.write_text(profile.token("pro", lic="OLD-PRO"))
    source = profile.root / "received.lic"
    source.write_text(profile.token("pro", lic="NEW-PRO"))
    installed = release_main.install_license_file(source, profile.data)
    assert installed == profile.data / "pro.lic"
    assert licensing.get_license().license_id == "NEW-PRO"
    assert old.exists()
    installed.unlink()
    assert licensing.get_license().license_id == "OLD-PRO"
    print("RESULT: PASS - new naming works without rewriting existing signed licenses.")


def test_signed_trial_keeps_original_limits_and_cannot_turn_into_another_trial(profile):
    print("TEST: Existing signed trial activation, quota and removal.")
    print("EXPECTED: Pro features/accounts, original seven-email limit and no new local trial.")
    profile.data.mkdir()
    today = profile.now[0].date()
    path = profile.data / "license.lic"
    path.write_text(profile.token(
        "trial", device_id="DEV-TEST", trial_start=today.isoformat(),
        trial_until=(today + timedelta(days=10)).isoformat(), daily_limit=7, initial_used=2,
    ))
    trial = licensing.get_license()
    assert trial.trial_valid and trial.max_accounts is None
    assert trial.features == licensing.PAID_FEATURES
    assert trial_usage.remaining_trial_emails(trial) == 5
    assert trial.trial_until == today + timedelta(days=10)
    path.unlink()
    free = licensing.get_license()
    assert free.free_valid and not free.trial_valid
    print("RESULT: PASS - signed dates/usage survive and removal cannot start another 30 days.")


def test_adapter_rechecks_expiry_between_fetch_and_reservation(profile):
    from gmail.account_manager import _SingleAccountView
    print("TEST: Trial ends after fetch but before authorization.")
    print("EXPECTED: The existing adapter applies the new Free quota without reconnecting.")
    trial = licensing.get_license()
    messages = [{"id": str(index)} for index in range(75)]
    client = SimpleNamespace(fetch_all_unread=lambda: messages)
    manager = SimpleNamespace(clients={"first": client})
    view = _SingleAccountView(
        manager, client, trial, 75, license_provider=licensing.get_license, account_id="first",
    )
    assert len(view.fetch_all_unread()) == 75
    profile.now[0] += timedelta(days=31)
    assert len(view.authorize_fetched_messages(messages)) == 50
    assert view.authorize_fetched_messages(messages) == []
    print("RESULT: PASS - stale trial snapshots do not bypass current quota.")


def test_connected_secondary_mailbox_is_blocked_after_expiry(profile):
    from gmail.account_manager import _SingleAccountView
    print("TEST: A secondary mailbox remains connected when trial expires.")
    print("EXPECTED: Fetches and read mutations stop; the client and its data are preserved.")
    trial = licensing.get_license()
    client = Mock()
    manager = SimpleNamespace(clients={"first": Mock(), "second": client})
    view = _SingleAccountView(
        manager, client, trial, 50, license_provider=licensing.get_license, account_id="second",
    )
    profile.now[0] += timedelta(days=31)
    with pytest.raises(licensing.LicenseError, match="first configured mailbox"):
        view.fetch_all_unread()
    with pytest.raises(licensing.LicenseError, match="first configured mailbox"):
        view.mark_as_read("email-id")
    client.fetch_all_unread.assert_not_called()
    client.mark_as_read.assert_not_called()
    assert manager.clients["second"] is client
    print("RESULT: PASS - stale connections cannot keep using additional mailboxes.")


def test_account_manager_recaps_between_accounts_in_the_same_scan(profile, monkeypatch):
    from gmail import account_manager
    print("TEST: Trial expires while the first account is being processed.")
    print("EXPECTED: The second account is skipped with an explanation, without reconnecting or deleting it.")
    manager = account_manager.GmailAccountManager.__new__(account_manager.GmailAccountManager)
    manager.clients = {"first@example.test": Mock(), "second@example.test": Mock()}
    manager.settings = SimpleNamespace()
    manager.llm_client = Mock()
    manager.expenses_agent = None
    manager._ensure_clients = Mock()
    manager._heal_corrupted_trackers = Mock()
    monkeypatch.setattr(account_manager.ReviewQueue, "record_decisions", Mock())

    def run(**kwargs):
        profile.now[0] += timedelta(days=31)
        return {"status": "success", "scanned": 1}

    factory = Mock(return_value=SimpleNamespace(run=run))
    monkeypatch.setattr(account_manager, "UnifiedGmailAPI", factory)
    result = manager.process_pending_emails()
    assert result["status"] == "success" and result["scanned"] == 1
    assert result["accounts"]["second@example.test"]["status"] == "free_account_limit"
    assert factory.call_count == 1
    manager.clients["second@example.test"].ensure_connected.assert_not_called()
    print("RESULT: PASS - account limits refresh during an already-running scan.")


def test_concurrent_first_launch_creates_one_trial_and_one_key(profile):
    print("TEST: Eight simultaneous first launches on a clean profile.")
    print("EXPECTED: One random vault secret and one common first-run timestamp.")
    with ThreadPoolExecutor(max_workers=8) as pool:
        licenses = list(pool.map(lambda _: licensing.get_license(), range(8)))
    assert all(license_.local_trial for license_ in licenses)
    assert len({license_.trial_ends_utc for license_ in licenses}) == 1
    assert len(profile.vault) == 1
    print("RESULT: PASS - initialization is serialized rather than resetting competing trials.")


def test_setup_uses_bundled_free_without_activation_or_starting_trial(profile, monkeypatch, capsys):
    import release_main
    print("TEST: License setup with the bundled static Free token.")
    print("EXPECTED: No seller request, vault access, or trial timestamp until actual launch.")
    monkeypatch.setattr("builtins.input", Mock(side_effect=AssertionError("No activation prompt")))
    monkeypatch.setattr(release_main.webbrowser, "open", Mock(side_effect=AssertionError("No seller request")))
    release_main.setup_license(profile.data)
    assert "Signed Free license is available" in capsys.readouterr().out
    assert not profile.vault and not (profile.data / ".trial_state").exists()
    print("RESULT: PASS - setup is activation-free and does not consume trial time.")


def test_seller_verifier_recognizes_static_free_without_starting_trial(profile, capsys):
    from scripts import license_tool
    print("TEST: Seller-side verification of a reusable Free token.")
    print("EXPECTED: Static Free is valid, without initializing customer trial state or accessing the vault.")
    license_tool.cmd_verify(SimpleNamespace(file=profile.root / "free.lic", device_id=None))
    assert "VALID static Free" in capsys.readouterr().out
    assert not profile.vault and not (profile.data / ".trial_state").exists()
    print("RESULT: PASS - token verification is separate from local trial activation.")


def test_invalid_pro_is_reported_without_invalidating_free_or_overwriting_it(profile, monkeypatch):
    print("TEST: An invalid Pro file is present beside an otherwise clean profile.")
    print("EXPECTED: Explicit warning, working Free trial, and unchanged invalid token for recovery.")
    profile.data.mkdir()
    warning = Mock()
    monkeypatch.setattr(licensing.logger, "warning", warning)
    path = profile.data / "pro.lic"
    path.write_bytes(b"\xff")
    assert licensing.get_license().local_trial
    assert path.read_bytes() == b"\xff"
    assert any("Installed license rejected" in call.args[0] for call in warning.call_args_list)
    print("RESULT: PASS - an invalid paid token is reported, not silently deleted or treated as Pro.")


def test_signed_trial_expiry_downgrades_without_starting_a_local_trial(profile):
    print("TEST: First launch with an already expired seller-issued trial.")
    print("EXPECTED: Capped Free starts immediately with the original first-run date retained.")
    profile.data.mkdir()
    today = profile.now[0].date()
    start = today - timedelta(days=31)
    (profile.data / "license.lic").write_text(profile.token(
        "trial", device_id="DEV-TEST", trial_start=start.isoformat(),
        trial_until=(today - timedelta(days=1)).isoformat(), daily_limit=7,
    ))
    free = licensing.get_license()
    assert free.free_valid and not free.trial_valid
    assert free.trial_start == start
    assert trial_usage.remaining_trial_emails(free) == 50
    print("RESULT: PASS - expired signed trials receive capped Free, not another 30 days.")
