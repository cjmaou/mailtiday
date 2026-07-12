# utils/secrets_vault.py
#
# Loads sensitive credentials (Gmail app passwords, Telegram bot token,
# encryption keys, etc.) from the OS-native secure credential store instead
# of a plaintext .env file:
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
from typing import Dict, Optional

logger = logging.getLogger(__name__)

SERVICE_NAME = "gmail_agent"
VAULT_ENTRY = "credentials"  # single JSON blob -> one OS vault prompt, not one per key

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


def _ensure_usable_backend() -> bool:
    """Make sure `keyring` has an actually-usable backend before we try to
    read/write anything. On headless Linux (servers, WSL, containers, no
    desktop session) there's no Secret Service daemon (gnome-keyring/kwallet)
    running, so the "recommended" backend raises NoKeyringError. Fall back to
    keyrings.alt's password-protected ENCRYPTED FILE backend in that case -
    it behaves like a portable vault file with a master password, which is
    exactly the "prompt vault password once" experience wanted here, and
    doesn't depend on any desktop session being present.
    """
    global _backend_ready
    if _backend_ready is not None:
        return _backend_ready

    if not _KEYRING_AVAILABLE:
        _backend_ready = False
        logger.warning(
            "⚠️ 'keyring' package not installed - secrets will fall back to "
            ".env/environment variables. Run: pip install keyring"
        )
        return False

    try:
        # A harmless probe: get_password() on a nonexistent entry returns
        # None if the backend works, or raises NoKeyringError if there's no
        # backend at all.
        keyring.get_password(SERVICE_NAME, "__probe__")
        _backend_ready = True
        return True
    except NoKeyringError:
        try:
            from keyrings.alt.file import EncryptedKeyring
            keyring.set_keyring(EncryptedKeyring())
            logger.info(
                "🔐 No OS Secret Service session found (common on headless "
                "Linux/servers/WSL) - using a password-protected encrypted "
                "vault file instead (keyrings.alt). You'll be asked to set a "
                "master password the first time, and to enter it on every "
                "subsequent run."
            )
            _backend_ready = True
            return True
        except ImportError:
            print(
                "\n❌ No usable keyring backend found, and 'keyrings.alt' isn't installed.\n"
                "   This happens on headless Linux/servers/WSL with no Secret Service "
                "daemon (gnome-keyring/kwallet) running.\n\n"
                "   Fix:\n"
                "     pip install keyrings.alt\n\n"
                "   This adds a password-protected encrypted vault FILE as a fallback "
                "backend - you'll set a master password once, then enter it on each run, "
                "same idea as a native OS vault but works without a desktop session.\n"
            )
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
    """Read the single JSON credential blob from the OS vault. Cached in
    memory after the first read so the vault is only unlocked once per
    process, even if get_secret() is called many times."""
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
    """Get a secret by name. Checks the OS vault first; falls back to
    .env/environment only if the vault doesn't have it (and warns, since
    that fallback path is exactly what the vault exists to avoid)."""
    vault = _load_vault_blob()
    if name in vault and vault[name]:
        return vault[name]

    env_val = os.getenv(name)
    if env_val:
        logger.warning(
            f"⚠️ {name} loaded from .env/environment, not the OS vault. "
            "Run `python -m utils.secrets_vault setup` to move it into the vault."
        )
        return env_val

    return default


def setup_vault():
    """Interactive one-time setup. Prompts for each credential and writes
    them as a single JSON blob into the OS-native vault (or the
    keyrings.alt encrypted-file fallback on headless systems). Truly secret
    fields (passwords, tokens, keys) are hidden via getpass; non-secret
    identifiers (email address, Telegram user ID) use a normal visible
    prompt so it's clear your keystrokes are being received."""
    import getpass

    if not _KEYRING_AVAILABLE:
        print("❌ The 'keyring' package isn't installed. Run: pip install keyring")
        return

    if not _ensure_usable_backend():
        return  # _ensure_usable_backend() already printed a clear explanation

    print("🔐 Gmail Agent - Secure Credential Setup")
    print(f"Backend in use: {_backend_name()}")
    print("Values are stored in your vault - never in a plaintext file, never logged.")
    print("Fields marked (hidden) won't show any characters as you type - that's normal.\n")

    blob = dict(_load_vault_blob(force_reload=True))

    # (label, key, hidden?)
    prompts = [
        ("Gmail address(es), comma-separated if you have multiple", "GMAIL_EMAIL", False),
        ("Gmail app password(s), comma-separated, matching the emails above 1:1", "GMAIL_APP_PASSWORD", True),
        ("Telegram bot token (leave blank to skip)", "TELEGRAM_BOT_TOKEN", True),
        ("Telegram user ID (leave blank to skip)", "TELEGRAM_USER_ID", False),
        ("Fernet encryption key (leave blank to auto-generate)", "ENCRYPTION_KEY", True),
        ("Prompt-manager encryption key (leave blank to reuse ENCRYPTION_KEY)", "PROMPT_ENCRYPTION_KEY", True),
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

    if not blob.get("PROMPT_ENCRYPTION_KEY"):
        blob["PROMPT_ENCRYPTION_KEY"] = blob["ENCRYPTION_KEY"]

    try:
        keyring.set_password(SERVICE_NAME, VAULT_ENTRY, json.dumps(blob))
    except Exception as e:
        print(f"\n❌ Failed to write to the vault: {e}")
        return

    global _cache
    _cache = blob
    print(f"\n✅ Saved {len(blob)} credential(s) to the vault ({_backend_name()}).")
    print("You can now remove these values from your .env file.")


def _mask_value(value: str) -> str:
    if not value:
        return "(empty)"
    if len(value) <= 4:
        return "*" * len(value)
    return value[:2] + "*" * (len(value) - 4) + value[-2:]


def show_vault(reveal: bool = False):
    """Print what's currently stored in the vault. Masked by default
    (e.g. `jo***********rd`) so it's safe to have on screen; pass
    reveal=True to see full values. Either way, this is for checking on
    YOUR OWN screen - don't paste --reveal output anywhere, including into
    a chat with an AI assistant, which is the whole reason this vault
    exists in the first place."""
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
            "  python -m utils.secrets_vault clear             # remove all stored credentials"
        )
