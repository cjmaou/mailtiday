from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Callable, Dict, Optional
from utils.file_lock import profile_file_lock

logger = logging.getLogger(__name__)

SERVICE_NAME = "gmail_agent"
VAULT_ENTRY = "credentials"

_vault_password_provided: bool = False
_vault_password: Optional[str] = None
KEYRING_PASSWORD_ENV = "GMAIL_AGENT_KEYRING_PASSWORD"

class VaultError(RuntimeError):
    pass


def _obtain_password() -> Optional[str]:
    """Keyring password from the parent process (env), else an interactive prompt.
    A process with no terminal (e.g. the MCP server child, whose stdin is the protocol pipe)
    returns None instead of prompting, so it can't hang or echo the password."""
    global _vault_password
    pw = os.environ.get(KEYRING_PASSWORD_ENV)
    if not pw:
        if not sys.stdin or not sys.stdin.isatty():
            logger.error(
                "Encrypted keyring password needed but no terminal is available; "
                "the parent process must pass it via %s", KEYRING_PASSWORD_ENV)
            return None
        import getpass
        pw = getpass.getpass("Please enter password for encrypted keyring: ")
    _vault_password = pw
    return pw


def _keyring_key_set(kr) -> bool:
    """True if the keyring already holds its password. Reading `kr.keyring_key` directly would
    make keyrings.alt prompt (getpass) itself, so inspect the stored values instead."""
    return bool(kr.__dict__.get("keyring_key") or kr.__dict__.get("_keyring_key"))


def get_unlocked_password() -> Optional[str]:
    """The keyring password already entered in this process (unlocks the backend first if needed)."""
    _ensure_usable_backend()
    return _vault_password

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
    try:
        if os.path.exists("/proc/version"):
            with open("/proc/version", "r") as version_file:
                is_wsl = (
                    "microsoft"
                    in version_file.read().lower()
                )

            if is_wsl:
                username = subprocess.check_output(
                    [
                        "cmd.exe",
                        "/c",
                        "echo %USERNAME%",
                    ],
                    stderr=subprocess.DEVNULL,
                ).decode().strip()

                if username:
                    return (
                        f"/mnt/c/Users/{username}/AppData/Local/"
                        "Python Keyring/keyring_pass.cfg"
                    )
    except Exception:
        pass

    return None


def _ensure_usable_backend() -> bool:
    global _backend_ready, _vault_password_provided

    if (
        _backend_ready is not None
        and _vault_password_provided
    ):
        return _backend_ready

    if not _KEYRING_AVAILABLE:
        _backend_ready = False
        return False

    try:
        from keyring.backends.macOS import Keyring as MacOSKeyring

        current_kr = keyring.get_keyring()
        if not isinstance(current_kr, MacOSKeyring):
            macos_kr = MacOSKeyring()
            macos_kr.get_password(SERVICE_NAME, "__probe__")
            keyring.set_keyring(macos_kr)
            current_kr = macos_kr

        _backend_ready = True
        return True

    except Exception:
        pass

    try:
        from keyrings.alt.file import EncryptedKeyring

        current_kr = keyring.get_keyring()

        if (
            isinstance(current_kr, EncryptedKeyring)
            or "EncryptedKeyring"
            in type(current_kr).__name__
        ):
            wsl_windows_path = (
                _get_wsl_windows_keyring_path()
            )

            if wsl_windows_path:
                os.makedirs(
                    os.path.dirname(wsl_windows_path),
                    exist_ok=True,
                )
                current_kr.file_path = wsl_windows_path

            if (
                not _keyring_key_set(current_kr)
                and not _vault_password_provided
            ):
                # stdout is reserved for MCP protocol messages.
                logger.debug(
                    "Initializing encrypted keyring context"
                )
                password = _obtain_password()
                if password is not None:
                    current_kr.keyring_key = password
                    _vault_password_provided = True

            _backend_ready = True
            return True

    except Exception:
        pass

    try:
        keyring.get_password(
            SERVICE_NAME,
            "__probe__",
        )
        _backend_ready = True
        return True

    except NoKeyringError:
        try:
            from keyrings.alt.file import EncryptedKeyring

            encrypted_kr = EncryptedKeyring()
            wsl_windows_path = (
                _get_wsl_windows_keyring_path()
            )

            if wsl_windows_path:
                os.makedirs(
                    os.path.dirname(wsl_windows_path),
                    exist_ok=True,
                )
                encrypted_kr.file_path = wsl_windows_path

            if (
                not _keyring_key_set(encrypted_kr)
                and not _vault_password_provided
            ):
                password = _obtain_password()
                if password is not None:
                    encrypted_kr.keyring_key = password
                    _vault_password_provided = True

            keyring.set_keyring(encrypted_kr)
            _backend_ready = True
            return True

        except ImportError:
            _backend_ready = False
            return False

    if _select_macos_keyring():
        _backend_ready = True
        return True


def _backend_name() -> str:
    if not _KEYRING_AVAILABLE:
        return "unavailable (keyring not installed)"

    if not _ensure_usable_backend():
        return "unavailable (no backend configured)"

    try:
        return keyring.get_keyring().name
    except Exception as error:
        return f"unknown ({type(error).__name__})"


def _load_vault_blob(
    force_reload: bool = False,
    *,
    strict: bool = False,
) -> Dict[str, str]:
    global _cache

    if _cache is not None and not force_reload:
        return _cache

    if (
        not _KEYRING_AVAILABLE
        or not _ensure_usable_backend()
    ):
        if strict:
            raise VaultError("Protected credential storage is unavailable; existing credentials were not changed.")
        _cache = {}
        return _cache

    try:
        raw = protected_keyring().get_password(
            SERVICE_NAME,
            VAULT_ENTRY,
        )
    except Exception as error:
        logger.error(
            "Could not access OS vault (%s, %s); unlock or restore protected credential storage.",
            _backend_name(),
            type(error).__name__,
        )
        if strict:
            raise VaultError("Cannot read protected credentials; unlock or restore the vault before editing.") from error
        _cache = {}
        return _cache

    if not raw:
        _cache = {}
        return _cache

    try:
        document = json.loads(raw)
        if not isinstance(document, dict) or any(
            not isinstance(key, str) or not isinstance(value, str) for key, value in document.items()
        ):
            raise ValueError("credential entries must be strings")
        _cache = document
        logger.debug(
            "Loaded %d credentials from OS vault (%s)",
            len(_cache),
            _backend_name(),
        )
    except ValueError as error:
        logger.error(
            "Vault entry is corrupted (expected a JSON object of credential strings)"
        )
        if strict:
            raise VaultError("The credential vault is corrupt; restore it before editing. Nothing was overwritten.") from error
        _cache = {}

    return _cache


def get_secret(
    name: str,
    default: Optional[str] = None,
) -> Optional[str]:
    vault = _load_vault_blob()

    if name in vault and vault[name]:
        return vault[name]

    env_value = os.getenv(name)

    if env_value:
        logger.warning(
            "%s loaded from the environment, not the OS vault. "
            "Run python -m utils.secrets_vault setup "
            "to move it into the vault.",
            name,
        )
        return env_value

    return default


class _LockedFileKeyring:
    def __init__(self, path: str):
        self.lock_path = Path(path + ".mailtiday.lock")

    def get_password(self, service: str, name: str) -> Optional[str]:
        with profile_file_lock(self.lock_path):
            return keyring.get_password(service, name)

    def set_password(self, service: str, name: str, value: str) -> None:
        with profile_file_lock(self.lock_path):
            keyring.set_password(service, name, value)

    def delete_password(self, service: str, name: str) -> None:
        with profile_file_lock(self.lock_path):
            keyring.delete_password(service, name)


def protected_keyring():
    """Return only a supported, unlocked user-side credential backend."""
    if not _KEYRING_AVAILABLE:
        raise RuntimeError("The keyring package is missing; install the declared dependencies.")
    if not _ensure_usable_backend():
        raise RuntimeError("Protected credential storage is unavailable; unlock your vault.")
    backend = keyring.get_keyring()
    module = type(backend).__module__
    encrypted_file = module == "keyrings.alt.file" and type(backend).__name__ == "EncryptedKeyring"
    if module not in {
        "keyring.backends.SecretService", "keyring.backends.macOS", "keyring.backends.Windows",
        "keyring.backends.chainer",
    } and not encrypted_file:
        raise RuntimeError("Credential storage requires a supported protected keyring backend.")
    if encrypted_file and not _keyring_key_set(backend):
        raise RuntimeError("Unlock the credential vault in the parent desktop process first.")
    return _LockedFileKeyring(str(backend.file_path)) if encrypted_file else keyring


def prepare_profile_secret_removal(root: Path) -> Callable[[], None]:
    """Preflight only this profile's keys, preserving shared/legacy vault entries."""
    from utils.trial_state import profile_storage_entries

    entries = profile_storage_entries(root)
    if (root / "accounts.json").is_symlink():
        raise VaultError("Refusing redirected account metadata during full wipe.")
    if (root / "accounts.json").exists():
        from utils.credential_store import CredentialStore
        entries.extend(CredentialStore(root).credential_entries())
    try:
        backend = protected_keyring()
        for service, name in entries:
            backend.get_password(service, name)
    except Exception as error:
        raise VaultError("Cannot verify profile credentials; unlock the protected vault before wiping.") from error

    def remove() -> None:
        try:
            for service, name in entries:
                if backend.get_password(service, name) is not None:
                    backend.delete_password(service, name)
        except Exception as error:
            raise VaultError("Could not remove all profile credentials. Retry the full wipe after unlocking the vault.") from error

    return remove


def setup_vault(*, install: bool = False):
    import getpass
    from utils.profile_lifecycle import ensure_profile_access
    from utils.runtime_paths import resolve_data_dir

    if not _KEYRING_AVAILABLE:
        raise VaultError("The keyring package is missing; install the declared dependencies.")

    if not _ensure_usable_backend():
        raise VaultError("Protected credential storage is unavailable.")
    ensure_profile_access(resolve_data_dir())

    print("MailTiday - Secure Credential Setup")
    print(f"Backend in use: {_backend_name()}")
    print(
        "Values are stored in your vault, "
        "not in a plaintext file."
    )
    print(
        "Hidden fields do not display typed characters.\n"
    )

    blob = dict(
        _load_vault_blob(force_reload=True, strict=True)
    )

    if install:
        from gmail.account_auth import AccountAuthError, AccountAuthStore, setup_account
        if not AccountAuthStore().accounts() and not blob.get("GMAIL_EMAIL") and not os.getenv("GMAIL_EMAIL"):
            try:
                setup_account(method="oauth")
            except (AccountAuthError, KeyboardInterrupt, EOFError) as exc:
                print(f"Gmail is not connected: {exc or 'setup canceled'}. Run --connect-gmail to retry.")
        return

    prompts = [
        (
            "Gmail address(es), comma-separated",
            "GMAIL_EMAIL",
            False,
        ),
        (
            "Gmail app password(s), comma-separated, "
            "matching the emails 1:1",
            "GMAIL_APP_PASSWORD",
            True,
        ),
        (
            "Telegram bot token (blank to skip)",
            "TELEGRAM_BOT_TOKEN",
            True,
        ),
        (
            "Telegram user ID (blank to skip)",
            "TELEGRAM_USER_ID",
            False,
        ),
    ]

    if not blob.get("GMAIL_EMAIL") and not os.getenv("GMAIL_EMAIL"):
        from gmail.account_auth import AccountAuthError, AccountAuthStore, setup_account

        if not AccountAuthStore().accounts():
            try:
                setup_account()
            except (AccountAuthError, KeyboardInterrupt, EOFError) as exc:
                print(f"Gmail is not connected: {exc or 'setup canceled'}. Run --connect-gmail to retry.")
        prompts = prompts[2:]

    for label, key, hidden in prompts:
        status = (
            "already set - Enter to keep"
            if blob.get(key)
            else "not set"
        )
        prompt_text = (
            f"{label} [{status}]"
            f"{' (hidden)' if hidden else ''}: "
        )

        value = (
            getpass.getpass(prompt_text)
            if hidden
            else input(prompt_text)
        ).strip()

        if value:
            blob[key] = value

    try:
        protected_keyring().set_password(
            SERVICE_NAME,
            VAULT_ENTRY,
            json.dumps(blob),
        )
    except Exception as error:
        raise VaultError("Failed to write credentials; unlock or restore protected storage.") from error

    global _cache
    _cache = blob

    print(
        f"\nSaved {len(blob)} credentials "
        f"to the vault ({_backend_name()})."
    )
    print(
        "You can now remove these values "
        "from your .env file."
    )


def _mask_value(value: str) -> str:
    if not value:
        return "(empty)"

    if len(value) <= 4:
        return "*" * len(value)

    return (
        value[:2]
        + "*" * (len(value) - 4)
        + value[-2:]
    )


def show_vault(reveal: bool = False):
    if not _KEYRING_AVAILABLE:
        print("The keyring package is not installed.")
        return

    if not _ensure_usable_backend():
        return

    blob = _load_vault_blob(force_reload=True)

    if not blob:
        print(
            "Vault is empty, unreadable, or not configured. "
            "Run: python -m utils.secrets_vault setup"
        )
        return

    print(
        f"Vault contents ({_backend_name()}):\n"
    )

    for key, value in blob.items():
        displayed = (
            value if reveal else _mask_value(value)
        )
        print(f"  {key} = {displayed}")

    if not reveal:
        print(
            "\nValues are masked. --reveal displays them; "
            "only use it on your own screen."
        )


def remove_secret(
    name: str,
    force: bool = False,
):
    if (
        not _KEYRING_AVAILABLE
        or not _ensure_usable_backend()
    ):
        print("No usable keyring backend.")
        return

    blob = dict(
        _load_vault_blob(force_reload=True, strict=True)
    )

    if name not in blob:
        print(
            f"Nothing to remove: {name} is not in the vault."
        )
        return

    del blob[name]

    try:
        protected_keyring().set_password(
            SERVICE_NAME,
            VAULT_ENTRY,
            json.dumps(blob),
        )
    except Exception as error:
        raise VaultError("Failed to update protected credentials; nothing was reported as removed.") from error

    global _cache
    _cache = blob

    print(
        f"Removed {name} from the vault "
        f"({len(blob)} credentials remain)."
    )


def clear_vault():
    if not _KEYRING_AVAILABLE:
        print("The keyring package is not installed.")
        return

    try:
        protected_keyring().delete_password(
            SERVICE_NAME,
            VAULT_ENTRY,
        )

        global _cache
        _cache = None

        print("Vault entry cleared.")

    except Exception as error:
        raise VaultError("Could not clear the legacy vault entry; unlock it and check whether it exists.") from error


def _select_macos_keyring() -> bool:
    """Select the direct macOS Keychain backend instead of the chainer."""
    if sys.platform != "darwin":
        return False
    try:
        from keyring.backends.macOS import Keyring as MacOSKeyring

        backend = keyring.get_keyring()
        if isinstance(backend, MacOSKeyring):
            return True

        direct_backend = MacOSKeyring()
        direct_backend.get_password(SERVICE_NAME, "__probe__")
        keyring.set_keyring(direct_backend)
        return True
    except Exception:
        return False


def set_secret(name: str, value: str) -> None:
    """Atomically store one secret in the existing protected vault blob."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Secret name must not be empty")
    blob = dict(_load_vault_blob(force_reload=True, strict=True))
    blob[name.strip()] = value
    try:
        protected_keyring().set_password(
            SERVICE_NAME,
            VAULT_ENTRY,
            json.dumps(blob),
        )
    except Exception as error:
        raise VaultError("Failed to write credential; unlock or restore protected storage.") from error
    global _cache
    _cache = blob


def main() -> None:
    args = sys.argv[1:]

    if args and args[0] == "setup":
        setup_vault()
    elif (
        args
        and args[0] == "remove"
        and len(args) > 1
    ):
        remove_secret(
            args[1],
            force="--force" in args,
        )
    elif args and args[0] == "clear":
        clear_vault()
    elif args and args[0] == "show":
        show_vault(
            reveal="--reveal" in args
        )
    else:
        print(
            "Usage:\n"
            "  python -m utils.secrets_vault setup\n"
            "  python -m utils.secrets_vault show\n"
            "  python -m utils.secrets_vault show --reveal\n"
            "  python -m utils.secrets_vault remove NAME\n"
            "  python -m utils.secrets_vault clear"
        )


if __name__ == "__main__":
    try:
        main()
    except VaultError as error:
        print(f"Credential operation failed: {error}", file=sys.stderr)
        sys.exit(1)