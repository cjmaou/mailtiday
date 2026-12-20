"""Readable, HMAC-authenticated local trial state; its random key stays in the OS vault."""
from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import secrets
import tempfile

from utils.license import LicenseError, TRIAL_DAILY_EMAIL_LIMIT
from utils.runtime_paths import resolve_data_dir
from utils import trial_usage
from utils.file_lock import profile_file_lock

_STORAGE_ERRORS: tuple[type[Exception], ...] = (OSError, ValueError, TypeError, KeyError, RuntimeError)
try:
    from keyring.errors import KeyringError
except ImportError:
    # Backend selection reports a missing optional keyring before any state access.
    pass
else:
    _STORAGE_ERRORS += (KeyringError,)

SERVICE = "mailtiday_trial_state"
USAGE_SERVICE = "mailtiday_free_usage"
TRIAL_DURATION = timedelta(days=30)
ROLLBACK_TOLERANCE = timedelta(minutes=5)

def profile_storage_entries(root: Path) -> list[tuple[str, str]]:
    account = hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()
    return [(USAGE_SERVICE, account)]


@dataclass(frozen=True)
class TrialStatus:
    active: bool
    first_run_utc: datetime
    ends_utc: datetime
    last_seen_utc: datetime
    reason: str = ""
    rollback_detected: bool = False
    days_remaining: int = 0


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _trial_dir() -> Path:
    return Path.home() / ".mailtiday" / "trials"


def _timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise ValueError("trial timestamps must be UTC")
    return parsed


def _canonical(state: dict) -> bytes:
    return json.dumps(state, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _save(path: Path, state: dict, key: bytes) -> None:
    signed = {**state, "hmac": hmac.new(key, _canonical(state), hashlib.sha256).hexdigest()}
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
            temporary = Path(output.name)
            json.dump(signed, output, sort_keys=True)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _state(now: datetime, *, first_run: datetime | None = None) -> tuple[Path, dict, bytes]:
    root = _trial_dir().resolve()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    from utils.license import current_device_id
    account = current_device_id()
    path = root / f"{account}.json"
    keyring = trial_usage._keyring()
    raw_key = keyring.get_password(SERVICE, account)
    if not path.exists() and raw_key is None:
        key = secrets.token_bytes(32)
        keyring.set_password(SERVICE, account, base64.b64encode(key).decode("ascii"))
        first = min(first_run, now) if first_run is not None else now
        state = {
            "v": 1, "first_run_utc": first.isoformat(), "last_seen_utc": now.isoformat(),
            "blocked": False, "trial_disabled": False,
        }
        _save(path, state, key)
        return path, state, key
    if not path.is_file() or raw_key is None:
        raise LicenseError("Trial state or protected key is missing; restore the state or install Pro.")
    key = base64.b64decode(raw_key, validate=True)
    if len(key) != 32:
        raise ValueError("invalid trial key")
    if path.stat().st_size > 16 * 1024:
        raise ValueError("oversized trial state")
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or set(document) != {
        "v", "first_run_utc", "last_seen_utc", "blocked", "trial_disabled", "hmac",
    }:
        raise ValueError("invalid trial state fields")
    signature = document.pop("hmac")
    expected = hmac.new(key, _canonical(document), hashlib.sha256).hexdigest()
    if not isinstance(signature, str) or not hmac.compare_digest(signature, expected):
        raise ValueError("trial state HMAC mismatch")
    first = _timestamp(document["first_run_utc"])
    last = _timestamp(document["last_seen_utc"])
    if (type(document["v"]) is not int or document["v"] != 1
            or type(document["blocked"]) is not bool
            or type(document["trial_disabled"]) is not bool
            or first > last):
        raise ValueError("invalid trial state values")
    return path, document, key


def _update(now: datetime, *, disable_trial: bool = False, first_run: datetime | None = None):
    path, state, key = _state(now, first_run=first_run)
    last = _timestamp(state["last_seen_utc"])
    if now + ROLLBACK_TOLERANCE < last:
        state["blocked"] = True
    if disable_trial:
        state["trial_disabled"] = True
    state["last_seen_utc"] = max(last, now).isoformat()
    _save(path, state, key)
    return path, state, key


def local_trial(*, disable_trial: bool = False, first_run: datetime | None = None) -> TrialStatus:
    try:
        with profile_file_lock(_trial_dir() / "trial.lock"):
            now = _utc_now()
            _, state, _ = _update(now, disable_trial=disable_trial, first_run=first_run)
        first = _timestamp(state["first_run_utc"])
        end = first + TRIAL_DURATION
        observed = _timestamp(state["last_seen_utc"])
        active = not state["blocked"] and not state["trial_disabled"] and observed < end
        reason = "" if active else (
            "Trial disabled after clock rollback or a completed signed trial."
            if state["blocked"] or state["trial_disabled"]
            else "The 30-day trial has ended; install Pro to resume processing."
        )
        remaining = max(0, math.ceil((end - observed).total_seconds() / 86400)) if active else 0
        return TrialStatus(active, first, end, observed, reason, state["blocked"], remaining)
    except LicenseError:
        raise
    except _STORAGE_ERRORS as exc:
        raise LicenseError(f"Trial state is unavailable or invalid: {exc}") from exc


def free_usage(count: int | None = None, *, today: date | None = None) -> int:
    """Keep Free quota usable independently of damaged or expired trial state."""
    if count is not None and count < 0:
        raise ValueError("count cannot be negative")
    try:
        with trial_usage._usage_lock():
            today = today or date.today()
            root = resolve_data_dir()
            account = hashlib.sha256(str(root).encode("utf-8")).hexdigest()
            marker = root / ".free_usage"
            keyring = trial_usage._keyring()
            raw = keyring.get_password(USAGE_SERVICE, account)
            if raw is None and not marker.exists():
                with marker.open("x", encoding="utf-8") as output:
                    os.chmod(marker, 0o600)
                    output.write(account)
                state = {"day": today.isoformat(), "used": 0}
                keyring.set_password(USAGE_SERVICE, account, json.dumps(state))
            elif raw is None or not marker.is_file() or marker.read_text(encoding="utf-8") != account:
                raise LicenseError("Protected Free quota or its marker is missing; restore quota storage.")
            else:
                state = json.loads(raw)
            if not isinstance(state, dict) or set(state) != {"day", "used"}:
                raise ValueError("invalid Free quota state")
            previous = date.fromisoformat(state["day"])
            if type(state["used"]) is not int or not 0 <= state["used"] <= TRIAL_DAILY_EMAIL_LIMIT:
                raise ValueError("invalid Free quota count")
            if today > previous:
                state.update(day=today.isoformat(), used=0)
            remaining = TRIAL_DAILY_EMAIL_LIMIT - state["used"]
            if count is None:
                keyring.set_password(USAGE_SERVICE, account, json.dumps(state))
                return remaining
            reserved = min(count, remaining)
            state["used"] += reserved
            keyring.set_password(USAGE_SERVICE, account, json.dumps(state))
            return reserved
    except LicenseError:
        raise
    except _STORAGE_ERRORS as exc:
        raise LicenseError(f"Protected Free usage is unavailable; unlock/restore trial storage: {exc}") from exc
