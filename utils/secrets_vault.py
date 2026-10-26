from __future__ import annotations
# utils/secrets_vault.py
#
# Loads sensitive credentials (Gmail app passwords, Telegram bot token,
# encryption keys, etc.) from the OS-native secure credential store instead
# of a plaintext config.env file:
#   - Windows  -> Credential Manager (DPAPI-backed)
#   - macOS    -> Keychain
#   - Linux    -> Secret Service (GNOME Keyring / KWallet), via the
#                 cross-platform `keyring` library
#
# All secrets are stored as ONE JSON blob under a single vault entry, so the
# OS only prompts for vault/keychain access ONCE per process run, instead of
# once per credential.
#
# Setup (run once, or whenever you need to add/change a secret):
#   python -m utils.secrets_vault setup
#
# Values are entered via getpass (never echoed to the terminal, never
# logged, never printed) and are not compatible with copy-pasting into a
# chat transcript by design - that's the whole point.

import json
import logging
import os
import subprocess
import sys
from typing import Dict, Optional

logger = logging.getLogger(__name__)

SERVICE_NAME = "gmail_agent"
VAULT_ENTRY = "credentials"  # single JSON blob -> one OS vault prompt, not one per key
# Add this right below the other global variable declarations at the top of utils/secrets_vault.py
_vault_password_provided: bool = False

try:
    import keyring
    from keyring.errors import NoKeyringError
    _KEYRING_AVAILABLE = True
except ImportError:
    _KEYRING_AVAILABLE = False
    class NoKeyringError(Exception):
        pass

_cache: Optional[Dict[str, str]] = None
_backend_ready: Optional[bool] = None


def _get_wsl_windows_keyring_path() -> Optional[str]:
    """Dynamically resolves the default Windows AppData Local directory path 
    from within a WSL environment."""
    try:
        if os.path.exists('/proc/version'):
            with open('/proc/version', 'r') as f:
                if 'microsoft' in f.read().lower():
                    username = subprocess.check_output(
                        ["cmd.exe", "/c", "echo %USERNAME%"], 
                        stderr=subprocess.DEVNULL
                    ).decode().strip()
                    if username:
                        return f"/mnt/c/Users/{username}/AppData/Local/Python Keyring/keyring_pass.cfg"
    except Exception:
        pass
    return None


def _ensure_usable_backend() -> bool:
    """Make sure `keyring` has an actually-usable backend before we try to
    read/write anything."""
    global _backend_ready, _vault_password_provided
    if _backend_ready is not None and _vault_password_provided:
        return _backend_ready

    if not _KEYRING_AVAILABLE:
        _backend_ready = False
        return False

    try:
        from keyrings.alt.file import EncryptedKeyring
        current_kr = keyring.get_keyring()
        
        if isinstance(current_kr, EncryptedKeyring) or "EncryptedKeyring" in type(current_kr).__name__:
            wsl_windows_path = _get_wsl_windows_keyring_path()
            if wsl_windows_path:
                os.makedirs(os.path.dirname(wsl_windows_path), exist_ok=True)
                current_kr.file_path = wsl_windows_path
            
            # Use process-level gate so we never issue double prompts
            if not getattr(current_kr, "keyring_key", None) and not _vault_password_provided:
                import getpass
                print("🔐 [Vault Lock] Initializing Secure Vault Context...")
                password = getpass.getpass("Please enter password for encrypted keyring: ")
                current_kr.keyring_key = password
                _vault_password_provided = True

            _backend_ready = True
            return True
    except Exception:
        pass
    
    # Mirror the same check inside the fallback block just below it
    try:
        keyring.get_password(SERVICE_NAME, "__probe__")
        _backend_ready = True
        return True
    except NoKeyringError:
        try:
            from keyrings.alt.file import EncryptedKeyring
            encrypted_kr = EncryptedKeyring()
            
            wsl_windows_path = _get_wsl_windows_keyring_path()
            if wsl_windows_path:
                os.makedirs(os.path.dirname(wsl_windows_path), exist_ok=True)
                encrypted_kr.file_path = wsl_windows_path

            if not getattr(encrypted_kr, "keyring_key", None) and not _vault_password_provided:
                import getpass
                password = getpass.getpass("Please enter password for encrypted keyring: ")
                encrypted_kr.keyring_key = password
                _vault_password_provided = True

            keyring.set_keyring(encrypted_kr)
            _backend_ready = True
            return True
        except ImportError:
            _backend_ready = False
            return False


def _backend_name() -> str:
    if not _KEYRING_AVAILABLE:
        return "unavailable (keyring not installed)"
    if not _ensure_usable_backend():
        return "unavailable (no backend configured)"
    try:
        return keyring.get_keyring().name
    except Exception as e:
        return f"unknown ({e})"


def _load_vault_blob(force_reload: bool = False) -> Dict[str, str]:
    """Read the single JSON credential blob from the OS vault."""
    global _cache
    if _cache is not None and not force_reload:
        return _cache

    if not _KEYRING_AVAILABLE or not _ensure_usable_backend():
        _cache = {}
        return _cache

    try:
        raw = keyring.get_password(SERVICE_NAME, VAULT_ENTRY)
    except Exception as e:
        logger.error(f"❌ Could not access OS vault ({_backend_name()}): {e}")
        _cache = {}
        return _cache

    if not raw:
        _cache = {}
        return _cache

    try:
        _cache = json.loads(raw)
        logger.info(f"🔐 Loaded {len(_cache)} credential(s) from OS vault ({_backend_name()})")
    except json.JSONDecodeError:
        logger.error("❌ Vault entry is corrupted (not valid JSON) - ignoring it.")
        _cache = {}

    return _cache


def get_secret(name: str, default: Optional[str] = None) -> Optional[str]:
    """Get a secret by name."""
    vault = _load_vault_blob()
    if name in vault and vault[name]:
        return vault[name]

    env_val = os.getenv(name)
    if env_val:
        logger.warning(
            f"⚠️ {name} loaded from config.env/environment, not the OS vault. "
            "Run `python -m utils.secrets_vault setup` to move it into the vault."
        )
        return env_val

    return default


def setup_vault():
    """Interactive one-time setup."""
    import getpass

    if not _KEYRING_AVAILABLE:
        print("❌ The 'keyring' package isn't installed. Run: pip install keyring")
        return

    if not _ensure_usable_backend():
        return

    print("🔐 Gmail Agent - Secure Credential Setup")
    print(f"Backend in use: {_backend_name()}")
    print("Values are stored in your vault - never in a plaintext file, never logged.")
    print("Fields marked (hidden) won't show any characters as you type - that's normal.\n")

    blob = dict(_load_vault_blob(force_reload=True))

    prompts = [
        ("Gmail address(es), comma-separated if you have multiple", "GMAIL_EMAIL", False),
        ("Gmail app password(s), comma-separated, matching the emails above 1:1", "GMAIL_APP_PASSWORD", True),
        ("Telegram bot token (leave blank to skip)", "TELEGRAM_BOT_TOKEN", True),
        ("Telegram user ID (leave blank to skip)", "TELEGRAM_USER_ID", False),
        ("Fernet encryption key (leave blank to auto-generate)", "ENCRYPTION_KEY", True),
    ]

    for label, key, hidden in prompts:
        status = "already set - Enter to keep" if blob.get(key) else "not set"
        prompt_text = f"{label} [{status}]{' (hidden)' if hidden else ''}: "
        value = (getpass.getpass(prompt_text) if hidden else input(prompt_text)).strip()
        if value:
            blob[key] = value

    if not blob.get("ENCRYPTION_KEY"):
        from cryptography.fernet import Fernet
        blob["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
        print("Generated a new ENCRYPTION_KEY.")

    # PROMPT_ENCRYPTION_KEY is retired: every encrypted file uses ENCRYPTION_KEY.
    if "PROMPT_ENCRYPTION_KEY" in blob:
        differed = blob["PROMPT_ENCRYPTION_KEY"] != blob["ENCRYPTION_KEY"]
        del blob["PROMPT_ENCRYPTION_KEY"]
        print("Removed the retired PROMPT_ENCRYPTION_KEY"
              + (" (it differed from ENCRYPTION_KEY but was never read)." if differed else "."))

    try:
        keyring.set_password(SERVICE_NAME, VAULT_ENTRY, json.dumps(blob))
    except Exception as e:
        print(f"\n❌ Failed to write to the vault: {e}")
        return

    global _cache
    _cache = blob
    print(f"\n✅ Saved {len(blob)} credential(s) to the vault ({_backend_name()}).")
    print("You can now remove these values from your config.env file.")


def _mask_value(value: str) -> str:
    if not value:
        return "(empty)"
    if len(value) <= 4:
        return "*" * len(value)
    return value[:2] + "*" * (len(value) - 4) + value[-2:]


def show_vault(reveal: bool = False):
    """Print what's currently stored in the vault."""
    if not _KEYRING_AVAILABLE:
        print("❌ The 'keyring' package isn't installed.")
        return
    if not _ensure_usable_backend():
        return

    blob = _load_vault_blob(force_reload=True)
    if not blob:
        print("Vault is empty, unreadable, or not set up yet. Run: python -m utils.secrets_vault setup")
        return

    print(f"🔐 Vault contents ({_backend_name()}):\n")
    for key, value in blob.items():
        print(f"  {key} = {value if reveal else _mask_value(value)}")

    if not reveal:
        print(
            "\n(Values masked. Re-run with --reveal to see full values - "
            "only on your own screen, never paste them elsewhere.)"
        )


def remove_secret(name: str, force: bool = False):
    """Delete one named secret from the vault blob, leaving everything else intact."""
    if not _KEYRING_AVAILABLE or not _ensure_usable_backend():
        print("❌ No usable keyring backend.")
        return
    if name == "ENCRYPTION_KEY" and not force:
        print("❌ Refusing to remove ENCRYPTION_KEY - your .enc files depend on it. Use --force if you really mean it.")
        return
    blob = dict(_load_vault_blob(force_reload=True))
    if name not in blob:
        print(f"Nothing to remove: {name} is not in the vault.")
        return
    del blob[name]
    try:
        keyring.set_password(SERVICE_NAME, VAULT_ENTRY, json.dumps(blob))
    except Exception as e:
        print(f"❌ Failed to write to the vault: {e}")
        return
    global _cache
    _cache = blob
    print(f"🗑️ Removed {name} from the vault ({len(blob)} credential(s) remain).")


def clear_vault():
    """Remove the stored credential blob from the OS vault entirely."""
    if not _KEYRING_AVAILABLE:
        print("❌ The 'keyring' package isn't installed.")
        return
    try:
        keyring.delete_password(SERVICE_NAME, VAULT_ENTRY)
        global _cache
        _cache = None
        print("🗑️ Vault entry cleared.")
    except Exception as e:
        print(f"Nothing to clear or an error occurred: {e}")


if __name__ == "__main__":
    import sys
    args = sys.argv[1:]
    if args and args[0] == "setup":
        setup_vault()
    elif args and args[0] == "remove" and len(args) > 1:
        remove_secret(args[1], force="--force" in args)
    elif args and args[0] == "clear":
        clear_vault()
    elif args and args[0] == "show":
        show_vault(reveal="--reveal" in args)
    else:
        print(
            "Usage:\n"
            "  python -m utils.secrets_vault setup            # add/update credentials\n"
            "  python -m utils.secrets_vault show              # list keys with masked values\n"
            "  python -m utils.secrets_vault show --reveal     # list keys with full values (your screen only)\n"
            "  python -m utils.secrets_vault remove NAME       # delete one secret, keep the rest\n"
            "  python -m utils.secrets_vault clear             # remove all stored credentials"
        )