"""License-derived keys for the separately delivered release resources."""
from __future__ import annotations

import base64
import hashlib
import os
from datetime import date
from pathlib import Path

from utils.license import LicenseError, _public_key_hex, _read_token, evaluate_token, verify_token


CONTENT_SALT = b"mailtiday-resource-key-v1"


def license_content_key(
    token: str, *, public_key_hex: str | None = None, seller: bool = False,
) -> bytes:
    token = token.strip()
    public_key = public_key_hex if public_key_hex is not None else _public_key_hex()
    payload = verify_token(token, public_key)
    device = payload.get("device_id") if seller else None
    if device is not None and not isinstance(device, str):
        raise LicenseError("invalid device ID in license")
    license_ = evaluate_token(token, public_key_hex=public_key, expected_device_id=device)
    if not license_.licensed and not license_.trial_valid:
        raise LicenseError(license_.reason or "A valid signed license is required.")
    if license_.trial_valid and not seller:
        if not license_.trial_start or not license_.trial_until or not (
            license_.trial_start <= date.today() < license_.trial_until
        ):
            raise LicenseError("Trial license is not within its valid period.")
    material = hashlib.pbkdf2_hmac("sha256", token.encode("utf-8"), CONTENT_SALT, 200_000, dklen=32)
    return base64.urlsafe_b64encode(material)


def current_content_key() -> bytes:
    explicit = os.getenv("GMAIL_LICENSE_FILE")
    data_dir = Path(os.getenv("GMAIL_AGENT_DATA_DIR", "~/.gmail_agent")).expanduser()
    path = Path(explicit).expanduser() if explicit else data_dir / "license.lic"
    try:
        token = _read_token(path)
    except OSError as exc:
        raise LicenseError(f"Cannot read license at {path}: {exc}") from exc
    if not token:
        raise LicenseError(f"License file is empty: {path}")
    return license_content_key(token)


def resource_key() -> bytes:
    if os.getenv("GMAIL_AGENT_COMPILED") == "1":
        return current_content_key()
    from utils.secrets_vault import get_secret

    key = get_secret("ENCRYPTION_KEY")
    if not key:
        raise RuntimeError("ENCRYPTION_KEY not found in the vault or environment.")
    return key.encode()
