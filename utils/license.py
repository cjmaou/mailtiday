"""Signed Free/Pro entitlements and the local full-Pro trial.

Pro is perpetual for eligible builds. Static Free licenses activate a locally
tracked 30-day trial, then capped Free. Existing signed trials retain their
original dates and signed daily limit. No private signing keys ship with the app.
"""
from __future__ import annotations

import base64
import binascii
import importlib
import json
import logging
import os
import platform
import subprocess
import hashlib
import re
import uuid
from datetime import date, datetime, timezone
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Optional, Sequence, TypeVar

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

logger = logging.getLogger(__name__)

# Bump on every release you ship. A license is valid for builds up to its updates_until.
BUILD_DATE = date(2026, 11, 9)
APP_MAJOR_VERSION = 1
TRIAL_DAILY_EMAIL_LIMIT = 50

LICENSE_FILENAME = "pro.lic"
LEGACY_LICENSE_FILENAME = "license.lic"
FREE_LICENSE_FILENAME = "free.lic"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
TRIAL_MAX_ACCOUNTS = 1
PAID_FEATURES = frozenset({"receipts", "reports"})
PURCHASE_INFO = "Contact the seller to buy a MailTiday Pro license, then install pro.lic in ~/.gmail_agent (or GMAIL_AGENT_DATA_DIR)."

_FEATURE_LABELS = {"receipts": "Estimated expense records", "reports": "Monthly and yearly reports"}

T = TypeVar("T")


class LicenseError(Exception):
    """The license file or token is invalid."""


def b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


@dataclass(frozen=True)
class License:
    licensed: bool
    edition: str                      # "free", "trial" or "pro"
    reason: str                       # entitlement/recovery explanation
    email: Optional[str] = None
    license_id: Optional[str] = None
    updates_until: Optional[date] = None
    max_accounts: Optional[int] = TRIAL_MAX_ACCOUNTS   # None = unlimited
    features: frozenset[str] = field(default_factory=frozenset)
    major_versions: frozenset[int] = field(default_factory=lambda: frozenset({1}))
    device_id: Optional[str] = None
    trial_daily_limit: int = TRIAL_DAILY_EMAIL_LIMIT
    trial_start: Optional[date] = None
    trial_until: Optional[date] = None
    trial_valid: bool = False
    trial_initial_used: int = 0
    free_valid: bool = False
    local_trial: bool = False
    trial_ends_utc: Optional[datetime] = None
    trial_days_remaining: Optional[int] = None

    def allows(self, feature: str) -> bool:
        return feature in self.features

    @property
    def processing_allowed(self) -> bool:
        return self.licensed or self.trial_valid or self.free_valid

    @property
    def daily_email_limit(self) -> Optional[int]:
        return None if self.licensed or self.local_trial else self.trial_daily_limit

    @property
    def display_name(self) -> str:
        if self.licensed:
            return "Pro"
        if self.local_trial and self.trial_valid:
            return "Free (30-day trial)"
        return "Trial" if self.trial_valid else "Free"


def _trial(reason: str) -> License:
    return License(licensed=False, edition="trial", reason=reason)


def _device_hash(parts: list[str]) -> str:
    digest = hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()
    return "DEV-" + digest[:20].upper()


def _mac_device_ids() -> tuple[str, str]:
    try:
        output = subprocess.check_output(
            ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise LicenseError("Cannot read the Mac platform UUID; check that ioreg is available.") from exc
    match = re.search(r'"IOPlatformUUID"\s*=\s*"([^"]+)"', output)
    if not match:
        raise LicenseError("Cannot find the Mac platform UUID in ioreg output.")
    try:
        platform_uuid = uuid.UUID(match.group(1))
    except ValueError as exc:
        raise LicenseError("The Mac platform UUID is invalid.") from exc
    if platform_uuid.int == 0:
        raise LicenseError("The Mac platform UUID is invalid.")
    stable_id = _device_hash(["Darwin", str(platform_uuid)])
    legacy_id = _device_hash(["Darwin", platform.node(), platform.machine(), output])
    return stable_id, legacy_id


def current_device_id() -> str:
    """Return a hashed device identifier; no raw machine identifiers are stored."""
    if platform.system() == "Darwin":
        return _mac_device_ids()[0]
    parts = [platform.system(), platform.node(), platform.machine()]
    if platform.system() == "Linux":
        for candidate in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
            try:
                parts.append(Path(candidate).read_text(encoding="utf-8").strip())
                break
            except OSError:
                pass
    elif platform.system() == "Windows":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"SOFTWARE\Microsoft\Cryptography") as key:
                parts.append(str(winreg.QueryValueEx(key, "MachineGuid")[0]))
        except (ImportError, OSError):
            pass
    return _device_hash(parts)


def _public_key_hex() -> str:
    try:
        module = importlib.import_module("utils.license_pubkey")
    except ImportError:
        return ""
    return str(getattr(module, "PUBLIC_KEY_HEX", ""))


def _free_public_key_hex() -> str:
    try:
        module = importlib.import_module("utils.license_pubkey")
    except ImportError:
        return ""
    return str(getattr(module, "FREE_PUBLIC_KEY_HEX", ""))


def _legacy_pro_public_key_hexes() -> tuple[str, ...]:
    try:
        module = importlib.import_module("utils.license_pubkey")
    except ImportError:
        return ()
    keys = getattr(module, "LEGACY_PRO_PUBLIC_KEY_HEXES", ())
    if not isinstance(keys, (tuple, list)) or not all(isinstance(key, str) for key in keys):
        raise LicenseError("invalid legacy Pro verification keys")
    return tuple(keys)


def verify_token(token: str, public_key_hex: Optional[str] = None) -> dict[str, object]:
    """Check the signature and return the payload. Raises LicenseError on any problem."""
    try:
        payload_b64, sig_b64 = token.strip().split(".")
        payload_bytes = b64d(payload_b64)
        signature = b64d(sig_b64)
        payload = json.loads(payload_bytes)
        if not isinstance(payload, dict):
            raise LicenseError("payload is not an object")
        # The unverified edition selects a key; it is trusted only after verification.
        edition = payload.get("edition", "pro")
        if edition not in ("pro", "trial", "free"):
            raise LicenseError(f"unknown license edition '{edition}'")
        pro_key = _public_key_hex()
        free_key = _free_public_key_hex()
        pro_keys = (bytes.fromhex(pro_key), *(bytes.fromhex(key) for key in _legacy_pro_public_key_hexes()))
        free_bytes = bytes.fromhex(free_key)
        if any(len(key) != 32 for key in pro_keys[1:]):
            raise LicenseError("invalid legacy Pro verification keys")
        if free_bytes and free_bytes in pro_keys:
            raise LicenseError("Free and Pro verification keys must be distinct")
        keys = (bytes.fromhex(public_key_hex),) if public_key_hex is not None else (
            (free_bytes,) if edition in ("trial", "free") else pro_keys
        )
        if (edition in ("trial", "free") and any(key in pro_keys for key in keys)) or (
            edition == "pro" and free_bytes and free_bytes in keys
        ):
            raise InvalidSignature
        for key in keys:
            try:
                Ed25519PublicKey.from_public_bytes(key).verify(signature, payload_bytes)
            except InvalidSignature:
                continue
            break
        else:
            raise InvalidSignature
    except (ValueError, binascii.Error, InvalidSignature) as exc:
        raise LicenseError("signature check failed") from exc
    return payload


def evaluate_token(
    token: str,
    *,
    public_key_hex: Optional[str] = None,
    build_date: date = BUILD_DATE,
    build_major: int = APP_MAJOR_VERSION,
    expected_device_id: Optional[str] = None,
) -> License:
    """Turn a token into a License; anything wrong yields a trial License with the reason."""
    key_hex = public_key_hex if public_key_hex is not None else _public_key_hex()
    if not key_hex:
        return _trial("license verification is not configured in this build")
    try:
        payload = verify_token(token, public_key_hex)
        if payload.get("v") != 1:
            raise LicenseError("unsupported license version")
        email = str(payload["email"])
        license_id = str(payload["lic"])
        edition = str(payload.get("edition", "pro"))
        device_id = payload.get("device_id")
        if device_id is not None:
            device_id = str(device_id)
            if expected_device_id is not None:
                valid_device_ids = (expected_device_id,)
            elif platform.system() == "Darwin":
                valid_device_ids = _mac_device_ids()
            else:
                valid_device_ids = (current_device_id(),)
            if device_id not in valid_device_ids:
                raise LicenseError("license is not valid for this device")
        major_values = payload.get("major_versions")
        if major_values is None:
            major_values = [payload.get("major", 1)]
        if not isinstance(major_values, list):
            raise LicenseError("invalid major version list")
        if not major_values or any(type(value) is not int or value < 1 for value in major_values):
            raise LicenseError("invalid major version list")
        major_versions = frozenset(major_values)
        if build_major not in major_versions:
            raise LicenseError(
                f"license does not cover major version {build_major}"
            )
        if edition == "free":
            if (not isinstance(payload.get("email"), str) or not email.strip()
                    or not isinstance(payload.get("lic"), str) or not license_id.strip()
                    or any(name in payload for name in (
                        "device_id", "trial_start", "trial_until", "updates_until",
                    ))):
                raise LicenseError("static Free licenses must be reusable and have nonempty identity claims")
            return License(
                False, "free", "", email=email, license_id=license_id,
                major_versions=major_versions, free_valid=True,
            )
        if edition == "trial":
            if not isinstance(device_id, str) or not device_id:
                raise LicenseError("trial license must be device-bound")
            if not re.fullmatch(r"[A-Za-z0-9-]{1,80}", license_id):
                raise LicenseError("invalid trial license identifier")
            start = date.fromisoformat(str(payload["trial_start"]))
            end = date.fromisoformat(str(payload["trial_until"]))
            daily_limit = payload["daily_limit"]
            initial_used = payload.get("initial_used", 0)
            if (end <= start or type(daily_limit) is not int
                    or not 1 <= daily_limit <= TRIAL_DAILY_EMAIL_LIMIT
                    or type(initial_used) is not int or not 0 <= initial_used <= daily_limit):
                raise LicenseError("invalid trial period or daily limit")
            return License(
                licensed=False, edition="trial", reason="", email=email,
                license_id=license_id, device_id=device_id,
                major_versions=major_versions, trial_start=start, trial_until=end,
                trial_daily_limit=daily_limit, trial_valid=True,
                trial_initial_used=initial_used,
                max_accounts=None, features=PAID_FEATURES,
            )
        updates_until = date.fromisoformat(str(payload["updates_until"]))
    except (LicenseError, KeyError, ValueError, TypeError) as exc:
        return _trial(f"invalid license ({exc})")

    if edition != "pro":
        return _trial(f"unknown license edition '{edition}'")
    if build_date > updates_until:
        return _trial(
            f"your license covers updates until {updates_until.isoformat()}; "
            f"this build is newer - renew the license or use an earlier build"
        )
    return License(
        licensed=True, edition="pro", reason="", email=email, license_id=license_id,
        updates_until=updates_until, max_accounts=None, features=PAID_FEATURES,
        major_versions=major_versions, device_id=device_id,
    )


def _read_token(path: Path) -> Optional[str]:
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return line
    return None


def load_license(path: Optional[Path] = None, *, data_dir: Optional[Path] = None) -> License:
    if path is None:
        from utils.runtime_paths import resolve_data_dir
        explicit = os.getenv("GMAIL_LICENSE_FILE")
        root = data_dir if data_dir is not None else resolve_data_dir()
        if explicit:
            return load_license(Path(explicit).expanduser())
        candidates = [root / LICENSE_FILENAME, root / LEGACY_LICENSE_FILENAME]
        if os.getenv("GMAIL_AGENT_COMPILED") != "1" and not any(item.exists() for item in candidates):
            candidates.extend((PROJECT_ROOT / LICENSE_FILENAME, PROJECT_ROOT / LEGACY_LICENSE_FILENAME))
        failures = []
        trial = None
        for candidate in candidates:
            if not candidate.exists():
                continue
            result = load_license(candidate)
            if result.licensed:
                return result
            if result.trial_valid and trial is None:
                trial = result
            else:
                failures.append(f"{candidate}: {result.reason or 'not a Pro/trial license'}")
        if failures:
            logger.warning("Installed license rejected: %s", "; ".join(failures))
        if trial is not None:
            return trial
        return _trial("; ".join(failures) or f"No signed license found at {', '.join(map(str, candidates))}")
    if not path.exists():
        return _trial(f"no {LICENSE_FILENAME} found at {path}")
    try:
        token = _read_token(path)
    except (OSError, UnicodeError) as exc:
        return _trial(f"cannot read {LICENSE_FILENAME} ({exc})")
    if not token:
        return _trial(f"{LICENSE_FILENAME} is empty")
    return evaluate_token(token)


def load_free_license(path: Optional[Path] = None) -> License:
    path = path if path is not None else PROJECT_ROOT / FREE_LICENSE_FILENAME
    result = load_license(path)
    if not result.free_valid or result.edition != "free":
        raise LicenseError(f"Invalid static Free license at {path}: {result.reason or 'edition must be free'}")
    return result


_cached: Optional[License] = None


def get_license(force_reload: bool = False) -> License:
    """Recheck entitlement and time at each protected operation, not just startup."""
    global _cached
    paid = load_license()
    signed_active = (
        paid.trial_valid and paid.trial_start is not None and paid.trial_until is not None
        and paid.trial_start <= date.today() < paid.trial_until
    )
    trial_failure = None
    state = None
    if signed_active and paid.trial_start is not None:
        from utils.trial_state import local_trial
        try:
            state = local_trial(
                disable_trial=True,
                first_run=datetime.combine(paid.trial_start, datetime.min.time(), timezone.utc),
            )
            signed_active = (
                not state.rollback_detected and paid.trial_until is not None
                and state.last_seen_utc.astimezone().date() < paid.trial_until
            )
        except LicenseError as exc:
            signed_active = False
            trial_failure = exc
    if paid.licensed or signed_active:
        result = paid
    else:
        try:
            free = paid if paid.free_valid else load_free_license()
        except LicenseError as exc:
            result = _trial(f"{paid.reason}; {exc}" if paid.reason else str(exc))
        else:
            from utils.trial_state import local_trial
            legacy_start = (
                datetime.combine(paid.trial_start, datetime.min.time(), timezone.utc)
                if paid.trial_valid and paid.trial_start is not None else None
            )
            try:
                if trial_failure is not None:
                    raise trial_failure
                state = state or local_trial(disable_trial=paid.trial_valid, first_run=legacy_start)
            except LicenseError as exc:
                result = replace(free, reason=str(exc))
            else:
                result = replace(
                    free, edition="trial" if state.active else "free",
                    max_accounts=None if state.active else TRIAL_MAX_ACCOUNTS,
                    features=PAID_FEATURES if state.active else frozenset(),
                    trial_valid=state.active, local_trial=state.active,
                    trial_start=state.first_run_utc.date(),
                    trial_until=state.ends_utc.date(), trial_ends_utc=state.ends_utc,
                    trial_days_remaining=state.days_remaining,
                    reason=state.reason,
                )
    if result.reason and (_cached is None or (_cached.edition, _cached.reason) != (result.edition, result.reason)):
        logger.warning("License status (%s): %s", result.display_name, result.reason)
    _cached = result
    return result


def limit_accounts(items: Sequence[T], lic: Optional[License] = None) -> list[T]:
    """Trim a list of mailboxes to what the license allows (the first N, in order)."""
    lic = lic or get_license()
    if lic.max_accounts is None or len(items) <= lic.max_accounts:
        return list(items)
    logger.warning(
        "Free mode allows %d mailbox(es); keeping the first configured account(s) and ignoring %d additional account(s).",
        lic.max_accounts, len(items) - lic.max_accounts,
    )
    return list(items[: lic.max_accounts])


def upgrade_text(feature: str) -> str:
    """Telegram-ready (Markdown) message for a feature capped Free doesn't include."""
    label = _FEATURE_LABELS.get(feature, feature)
    return f"🔒 *{label}* is not available in capped Free mode.\n\n{PURCHASE_INFO}"
