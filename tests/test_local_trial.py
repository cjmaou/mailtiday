import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from utils import license as licensing
from utils import trial_state, trial_usage


@pytest.fixture
def trial(monkeypatch, tmp_path):
    now = [datetime(2026, 12, 20, tzinfo=timezone.utc)]
    vault = {}
    keyring = SimpleNamespace(
        get_password=lambda service, account: vault.get((service, account)),
        set_password=lambda service, account, value: vault.__setitem__((service, account), value),
    )
    monkeypatch.setattr(licensing, "current_device_id", lambda: "DEV-TEST")
    monkeypatch.setattr(licensing, "load_license", lambda: licensing._trial("no Pro"))
    monkeypatch.setattr(trial_usage, "_keyring", lambda: keyring)
    monkeypatch.setattr(trial_state, "_trial_dir", lambda: tmp_path / "device-trial")
    monkeypatch.setattr(trial_state, "_utc_now", lambda: now[0])
    return SimpleNamespace(now=now, vault=vault, path=tmp_path / "device-trial" / "DEV-TEST.json")


def test_trial_expires_exactly_after_thirty_days(trial):
    first = licensing.get_license()
    assert first.trial_valid and first.trial_days_remaining == 30
    assert first.max_accounts is None and first.daily_email_limit is None
    trial.now[0] += timedelta(days=30, microseconds=-1)
    assert licensing.get_license().processing_allowed
    trial.now[0] += timedelta(microseconds=1)
    assert not licensing.get_license().processing_allowed


@pytest.mark.parametrize("damage", ["state", "key", "tamper"])
def test_damaged_trial_never_starts_over(trial, damage):
    assert licensing.get_license().trial_valid
    if damage == "state":
        trial.path.unlink()
    elif damage == "key":
        trial.vault.clear()
    else:
        state = json.loads(trial.path.read_text())
        state["first_run_utc"] = "2020-01-01T00:00:00+00:00"
        trial.path.write_text(json.dumps(state))
    result = licensing.get_license()
    assert not result.processing_allowed and result.reason


def test_rollback_remains_blocked_after_clock_recovers(trial):
    assert licensing.get_license().trial_valid
    original = trial.now[0]
    trial.now[0] -= timedelta(minutes=5)
    assert licensing.get_license().trial_valid
    trial.now[0] -= timedelta(microseconds=1)
    assert not licensing.get_license().processing_allowed
    trial.now[0] = original + timedelta(hours=1)
    assert not licensing.get_license().processing_allowed


def test_concurrent_first_launches_share_trial(trial):
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: licensing.get_license(), range(8)))
    assert all(result.trial_valid for result in results)
    assert len({result.trial_ends_utc for result in results}) == 1
    assert len(trial.vault) == 1


def test_expiry_is_rechecked_between_fetch_and_action(trial):
    from gmail.account_manager import _SingleAccountView

    client = SimpleNamespace(fetch_all_unread=lambda: [{"id": "1"}])
    manager = SimpleNamespace(clients={"account": client})
    view = _SingleAccountView(manager, client, license_provider=licensing.get_license, account_id="account")
    assert view.fetch_all_unread() == [{"id": "1"}]
    trial.now[0] += timedelta(days=30)
    with pytest.raises(licensing.LicenseError, match="ended"):
        view.authorize_fetched_messages([{"id": "1"}])
