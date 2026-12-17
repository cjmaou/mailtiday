"""Local trial usage stored in the credential keyring."""
from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Generator

from utils.license import License, LicenseError
from utils.runtime_paths import resolve_data_dir
from utils.file_lock import profile_file_lock

_SERVICE = "gmail_agent_trial"


def _keyring():
    from utils import secrets_vault

    try:
        return secrets_vault.protected_keyring()
    except LicenseError:
        raise
    except Exception as exc:
        raise LicenseError(f"Cannot access protected trial storage: {exc}") from exc


def _marker(license_id: str) -> Path:
    return resolve_data_dir() / "trial-activation" / license_id


@contextmanager
def _usage_lock() -> Generator[None, None, None]:
    try:
        with profile_file_lock(resolve_data_dir() / "trial-usage.lock"):
            yield
    except OSError as exc:
        raise LicenseError(f"Cannot lock trial usage: {exc}") from exc


def _validate_trial(lic: License, today: date) -> None:
    if not lic.trial_valid or not lic.license_id or not lic.trial_start or not lic.trial_until:
        raise LicenseError(lic.reason or "A signed trial license is required.")
    if today < lic.trial_start:
        raise LicenseError("Trial has not started, or the system clock is incorrect.")
    if today >= lic.trial_until:
        raise LicenseError("Trial has expired; contact the seller for an upgrade.")


def _read_state(lic: License, today: date) -> tuple[ModuleType, dict]:
    _validate_trial(lic, today)
    keyring = _keyring()
    if lic.license_id is None:
        raise LicenseError("A signed trial license is required.")
    marker = _marker(lic.license_id)
    try:
        raw = keyring.get_password(_SERVICE, lic.license_id)
        if not marker.exists() and raw is None:
            marker.parent.mkdir(parents=True, exist_ok=True)
            with marker.open("x", encoding="utf-8") as file:
                file.write(lic.license_id)
            state = {"license_id": lic.license_id, "day": today.isoformat(), "used": lic.trial_initial_used}
            keyring.set_password(_SERVICE, lic.license_id, json.dumps(state))
            return keyring, state
        if not marker.is_file() or marker.read_text(encoding="utf-8") != lic.license_id or raw is None:
            raise LicenseError("Trial usage state is missing; contact the seller for recovery.")
        state = json.loads(raw)
        if not isinstance(state, dict) or state.get("license_id") != lic.license_id:
            raise ValueError("invalid trial identity")
        previous_day = date.fromisoformat(state["day"])
        used = state["used"]
        if type(used) is not int or not 0 <= used <= lic.trial_daily_limit:
            raise ValueError("invalid usage count")
        if today < previous_day:
            raise LicenseError("System clock moved backwards; restore the correct date.")
        if today > previous_day:
            state = {"license_id": lic.license_id, "day": today.isoformat(), "used": 0}
        return keyring, state
    except LicenseError:
        raise
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise LicenseError(f"Trial usage state is unavailable or invalid; contact the seller: {exc}") from exc
    except Exception as exc:
        raise LicenseError(f"Cannot access protected trial storage: {exc}") from exc


def remaining_trial_emails(lic: License, *, today: date | None = None) -> int:
    if lic.free_valid and not lic.trial_valid:
        from utils.trial_state import free_usage
        return free_usage(today=today)
    today = today or date.today()
    _validate_trial(lic, today)
    with _usage_lock():
        _, state = _read_state(lic, today)
        return lic.trial_daily_limit - state["used"]


def reserve_trial_emails(lic: License, count: int, *, today: date | None = None) -> int:
    """Reserve usage before processing, so failures do not allow quota bypass."""
    if lic.free_valid and not lic.trial_valid:
        from utils.trial_state import free_usage
        return free_usage(count, today=today)
    if count < 0:
        raise ValueError("count cannot be negative")
    today = today or date.today()
    _validate_trial(lic, today)
    with _usage_lock():
        keyring, state = _read_state(lic, today)
        reserved = min(count, lic.trial_daily_limit - state["used"])
        state["used"] += reserved
        try:
            keyring.set_password(_SERVICE, lic.license_id, json.dumps(state))
        except Exception as exc:
            raise LicenseError(f"Cannot save protected trial usage: {exc}") from exc
        return reserved
