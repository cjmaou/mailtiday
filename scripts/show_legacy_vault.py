#!/usr/bin/env python3
"""
scripts/show_legacy_vault.py — READ-ONLY viewer for the "other" vault.

The previous rotatekeyring.py never applied the WSL/Windows keyring path (it was
missing `import subprocess`), so it read/wrote the keyring backend's DEFAULT file
instead of the one utils.secrets_vault uses. This script opens exactly that default
backend, without any of secrets_vault's path overrides, and shows what is stored in
gmail_agent/credentials.

  - Encryption keys are printed in full; every other secret is masked.
  - Nothing is ever written, created or deleted.
  - If config/*.enc exists, it reports which of those files the legacy key decrypts.

Usage:
    python scripts/show_legacy_vault.py
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

try:
    import keyring
except ImportError:
    sys.exit("❌ Missing: pip install keyring")

SERVICE, ENTRY = "gmail_agent", "credentials"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"


def mask(value: str) -> str:
    if not value:
        return "(empty)"
    return "*" * len(value) if len(value) <= 4 else value[:2] + "*" * (len(value) - 4) + value[-2:]


def candidate_files() -> list[Path]:
    """Keyring files that exist on this machine, so you can see which vaults there are."""
    data_home = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    found = [data_home / "python_keyring" / n for n in ("crypted_pass.cfg", "keyring_pass.cfg")]
    found += list(Path("/mnt/c/Users").glob("*/AppData/Local/Python Keyring/*.cfg")) if Path("/mnt/c/Users").exists() else []
    return [p for p in found if p.exists()]


def main() -> None:
    print("=" * 60)
    print("🔎 LEGACY VAULT (keyring backend default - no secrets_vault overrides)")
    print("=" * 60)

    files = candidate_files()
    print("Keyring files on this machine:")
    for p in files or []:
        print(f"   • {p}   ({p.stat().st_size} bytes, modified {datetime.fromtimestamp(p.stat().st_mtime):%Y-%m-%d %H:%M})")
    if not files:
        print("   (none found in the usual locations)")

    backend = keyring.get_keyring()
    print(f"\nDefault backend : {backend.name}")
    path = getattr(backend, "file_path", None)
    if path:
        print(f"Default file    : {path}")
        if not Path(path).exists():
            # EncryptedKeyring would CREATE a new file (and ask you to set a password) on first access.
            sys.exit("❌ That file doesn't exist, so there is nothing to read. Not touching it.")
        print("(You'll be asked for that keyring's password - the same one you enter for the vault.)\n")

    try:
        raw = keyring.get_password(SERVICE, ENTRY)
    except Exception as exc:
        sys.exit(f"❌ Could not read the legacy vault: {exc}")
    if not raw:
        sys.exit(f"❌ No {SERVICE}/{ENTRY} entry in this vault.")
    try:
        blob = json.loads(raw)
    except json.JSONDecodeError:
        sys.exit("❌ Entry exists but is not valid JSON.")

    print(f"🔐 {SERVICE}/{ENTRY}")
    for name, value in blob.items():
        print(f"   {name} = {value if 'ENCRYPTION_KEY' in name else mask(str(value))}")

    key = blob.get("ENCRYPTION_KEY")
    enc_files = sorted(CONFIG_DIR.glob("*.enc")) if CONFIG_DIR.exists() else []
    if key and enc_files:
        try:
            from cryptography.fernet import Fernet, InvalidToken
            fernet = Fernet(key.encode())
        except Exception:
            print("\n⚠️  Legacy ENCRYPTION_KEY isn't a valid Fernet key; skipping the file check.")
            fernet = None
        if fernet:
            print("\n📂 Does the legacy ENCRYPTION_KEY decrypt your config files?")
            for f in enc_files:
                try:
                    fernet.decrypt(f.read_bytes())
                    print(f"   ✅ yes  {f.name}")
                except InvalidToken:
                    print(f"   ❌ no   {f.name}")
    print("\n⚠️  Keys are printed in full - keep them out of logs, chat and screenshots.")
    print("=" * 60)


if __name__ == "__main__":
    main()
