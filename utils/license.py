"""MailTiday offline license verification and trial gating.

A license is a single line ``<payload>.<signature>`` (base64url) in ``license.lic`` in
the user data directory (with a project-root fallback for source runs).
The payload is JSON signed with Ed25519 by the seller's private key;
the app ships only the public key (utils/license_pubkey.py, written by
``scripts/license_tool.py init``), so it can verify licenses but never create them.

With a valid signed trial license:
    * one mailbox only (``max_accounts == 1``)
    * no generated expense estimates (feature "receipts")

Without a valid license, email processing is disabled.

Monthly/yearly Telegram reports require the paid "reports" entitlement.
See docs/LICENSING.md for the current technical limits.

Licenses never expire. ``updates_until`` limits which *builds* a key unlocks: a build
dated after that day falls back to trial until the customer gets a renewed key, while
older builds keep working forever.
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
from datetime import date
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence, TypeVar

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

logger = logging.getLogger(__name__)

# Bump on every release you ship. A license is valid for builds up to its updates_until.
BUILD_DATE = date(2026, 11, 9)
APP_MAJOR_VERSION = 1
TRIAL_DAILY_EMAIL_LIMIT = 50

LICENSE_FILENAME = "license.lic"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
TRIAL_MAX_ACCOUNTS = 1
PAID_FEATURES = frozenset({"receipts", "reports"})
PURCHASE_INFO = "Contact the seller to buy a MailTiday Pro license, then save license.lic in ~/.gmail_agent (or GMAIL_AGENT_DATA_DIR)."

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
    edition: str                      # "pro" or "trial"
    reason: str                       # why this is a trial (empty when licensed)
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

    def allows(self, feature: str) -> bool:
        return feature in self.features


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
        if edition not in ("pro", "trial"):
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
            (free_bytes,) if edition == "trial" else pro_keys
        )
        if (edition == "trial" and any(key in pro_keys for key in keys)) or (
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


def load_license(path: Optional[Path] = None) -> License:
    if path is None:
        explicit = os.getenv("GMAIL_LICENSE_FILE")
        data_dir = Path(os.getenv("GMAIL_AGENT_DATA_DIR", "~/.gmail_agent")).expanduser()
        user_license = data_dir / LICENSE_FILENAME
        path = (
            Path(explicit).expanduser() if explicit else
            user_license if user_license.exists() or os.getenv("GMAIL_AGENT_COMPILED") == "1" else
            PROJECT_ROOT / LICENSE_FILENAME
        )
    if not path.exists():
        return _trial(f"no {LICENSE_FILENAME} found at {path}")
    try:
        token = _read_token(path)
    except OSError as exc:
        return _trial(f"cannot read {LICENSE_FILENAME} ({exc})")
    if not token:
        return _trial(f"{LICENSE_FILENAME} is empty")
    return evaluate_token(token)


_cached: Optional[License] = None


def get_license(force_reload: bool = False) -> License:
    """Process-wide license, read once. Pass force_reload=True after replacing the file."""
    global _cached
    if _cached is None or force_reload:
        _cached = load_license()
    return _cached


def limit_accounts(items: Sequence[T], lic: Optional[License] = None) -> list[T]:
    """Trim a list of mailboxes to what the license allows (the first N, in order)."""
    lic = lic or get_license()
    if lic.max_accounts is None or len(items) <= lic.max_accounts:
        return list(items)
    logger.warning(
        "Trial mode allows %d mailbox(es); ignoring %d additional account(s).",
        lic.max_accounts, len(items) - lic.max_accounts,
    )
    return list(items[: lic.max_accounts])


def upgrade_text(feature: str) -> str:
    """Telegram-ready (Markdown) message for a feature the trial doesn't include."""
    label = _FEATURE_LABELS.get(feature, feature)
    return f"🔒 *{label}* is not available in trial mode.\n\n{PURCHASE_INFO}"
