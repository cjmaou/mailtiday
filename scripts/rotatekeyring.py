#!/usr/bin/env python3
"""
scripts/rotatekeyring.py — Rotate ENCRYPTION_KEY: generate a new Fernet key,
re-encrypt all config/*.enc files, update the unified secrets vault entry
(gmail_agent/credentials) and delete plaintext *.json in config/.

The vault is accessed through utils.secrets_vault itself (same backend selection,
same WSL keyring file, same password prompt), so this script can never end up
talking to a different vault than the agent.

Usage:
    python scripts/rotatekeyring.py             # dry-run (shows what would change)
    python scripts/rotatekeyring.py --apply     # execute for real
    python scripts/rotatekeyring.py --show      # show vault contents (encryption keys in full,
                                                # other secrets masked)
    python scripts/rotatekeyring.py --list-enc  # list config/*.enc files and whether they decrypt
    python scripts/rotatekeyring.py --dump              # print ALL decrypted config/*.enc files
    python scripts/rotatekeyring.py --dump bank         # only files whose name contains "bank"
    python scripts/rotatekeyring.py --dump bank --redact  # also mask values of secret-looking keys
    python scripts/rotatekeyring.py --dump bank > bank_templates.txt   # save to share (status
                                                # messages go to stderr, so the file stays clean)

--list-enc and --dump are READ-ONLY: nothing in config/ or the vault is modified.

Safety model (--apply):
    1. Every .enc file is decrypted in memory with the old key first; any failure aborts
       before anything is touched.
    2. Backups of every .enc file are written.
    3. The vault is updated and read back to confirm the write.
    4. Files are rewritten atomically (temp file + rename).
    5. Everything is verified end to end using the key read back from the vault.
    If step 3, 4 or 5 fails, the files and the vault are rolled back automatically.
"""
from __future__ import annotations

import argparse
import base64
import fnmatch
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

# ── Project paths (must be set before importing project modules) ──────────────
PROJECT_ROOT  = Path(__file__).resolve().parent.parent   # scripts/ → project root
CONFIG_DIR    = PROJECT_ROOT / "config"
BACKUP_SUFFIX = f".bak_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.runtime_paths import resolve_env_file

CONFIG_ENV = resolve_env_file(PROJECT_ROOT)

# ── Dependency check ──────────────────────────────────────────────────────────
try:
    from cryptography.fernet import Fernet, InvalidToken
except ImportError:
    sys.exit("❌ Missing: pip install cryptography")

try:
    import keyring
except ImportError:
    sys.exit("❌ Missing: pip install keyring")

try:
    # Single source of truth for the vault: backend selection, WSL path, password prompt.
    from utils import secrets_vault as vault
except ImportError as exc:
    sys.exit(f"❌ Cannot import utils.secrets_vault from {PROJECT_ROOT}: {exc}")

PREVIOUS_KEY_FIELD = "ENCRYPTION_KEY_PREVIOUS"


# ── Vault access (all through utils.secrets_vault) ────────────────────────────
def open_vault(out=None) -> None:
    """Initialise the exact backend the agent uses; exits if there isn't one.
    `out` is where the status lines go (stderr for --dump, so stdout carries only the content)."""
    out = out or sys.stdout
    try:
        usable = vault._ensure_usable_backend()
    except Exception as exc:  # locked / broken keyring can raise anything during the probe
        sys.exit(f"❌ Could not initialise the keyring backend: {exc}")
    if not usable:
        sys.exit("❌ No usable keyring backend (same check utils.secrets_vault performs).")
    backend = keyring.get_keyring()
    location = getattr(backend, "file_path", None)
    print(f"🔐 Vault backend : {vault._backend_name()}", file=out)
    if location:
        print(f"   Vault file    : {location}", file=out)
    print(f"   Vault entry   : {vault.SERVICE_NAME}/{vault.VAULT_ENTRY}", file=out)


def read_vault_blob() -> dict[str, str] | None:
    """Raw read of the credential blob. Returns None if the entry doesn't exist.

    Raises on any read/parse failure instead of returning {}: writing back a blob
    built from a failed read would wipe every other credential in the vault.
    """
    raw = keyring.get_password(vault.SERVICE_NAME, vault.VAULT_ENTRY)
    if not raw:
        return None
    blob = json.loads(raw)
    if not isinstance(blob, dict):
        raise ValueError("vault entry is not a JSON object")
    return blob


def write_vault_blob(blob: dict[str, str]) -> None:
    keyring.set_password(vault.SERVICE_NAME, vault.VAULT_ENTRY, json.dumps(blob))
    vault._cache = dict(blob)  # keep secrets_vault's in-process cache coherent


def restore_vault_blob(original: dict[str, str] | None) -> None:
    if original is None:
        try:
            keyring.delete_password(vault.SERVICE_NAME, vault.VAULT_ENTRY)
        except Exception:
            pass
        vault._cache = None
    else:
        write_vault_blob(original)


def show_vault_contents() -> None:
    """Print the vault entry. Encryption keys are shown in full (needed for manual
    encrypt/decrypt); every other secret stays masked."""
    open_vault()
    try:
        blob = read_vault_blob()
    except Exception as exc:
        sys.exit(f"❌ Could not read the vault entry: {exc}")
    if not blob:
        sys.exit("❌ Vault entry is empty or not found.")

    print("=" * 60)
    print(f"🔐 VAULT CONTENTS ({vault.SERVICE_NAME}/{vault.VAULT_ENTRY})")
    print("=" * 60)
    for name, value in blob.items():
        full = "ENCRYPTION_KEY" in name
        print(f"  {name} = {value if full else vault._mask_value(str(value))}")
    print("=" * 60)
    print("⚠️  Encryption keys are printed in full above - keep them out of logs, chat and screenshots.")


# ── Key / file helpers ────────────────────────────────────────────────────────
def load_old_key(blob: dict[str, str] | None) -> str:
    """Current key: vault first (what the agent uses), .env only as a fallback."""
    if blob and blob.get("ENCRYPTION_KEY"):
        print(f"🔑 Old key source: vault ({vault.SERVICE_NAME}/{vault.VAULT_ENTRY} -> ENCRYPTION_KEY)")
        return blob["ENCRYPTION_KEY"]

    if CONFIG_ENV.exists():
        for line in CONFIG_ENV.read_text().splitlines():
            line = line.strip()
            if line.startswith("ENCRYPTION_KEY=") and not line.startswith("#"):
                val = line.split("=", 1)[1].strip().strip("'\"")
                if val:
                    print("⚠️  Old key source: .env (plaintext fallback) - vault has no ENCRYPTION_KEY yet")
                    return val

    sys.exit("❌ Could not find ENCRYPTION_KEY in the vault or .env.")


def discover_enc_files() -> list[Path]:
    if not CONFIG_DIR.exists():
        sys.exit(f"❌ config/ directory not found at {CONFIG_DIR}")
    files = sorted(CONFIG_DIR.glob("*.enc"))
    if not files:
        sys.exit(f"❌ No *.enc files found in {CONFIG_DIR}")
    return files


def discover_json_files() -> list[Path]:
    return sorted(CONFIG_DIR.glob("*.json"))


def agent_running() -> bool | None:
    """True/False if the agent's single-instance lock can be inspected, None if unknown."""
    try:
        import fcntl
        from gmail.settings import get_settings
        settings = get_settings()
        lock_dir = getattr(settings, "cache_dir", None) or settings.log_file.parent
        lock_path = Path(lock_dir) / "gmail_agent.lock"
        if not lock_path.exists():
            return False
        with open(lock_path, "a") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return True
            fcntl.flock(fh, fcntl.LOCK_UN)
        return False
    except Exception:
        return None


def atomic_write(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def decrypt_all(files: list[Path], old_fernet: Fernet) -> dict[Path, bytes] | None:
    """Phase 1: decrypt everything in memory. None if any file fails."""
    plaintexts: dict[Path, bytes] = {}
    ok = True
    for path in files:
        rel = path.relative_to(PROJECT_ROOT)
        try:
            plaintexts[path] = old_fernet.decrypt(path.read_bytes())
            print(f"   ✅ decrypts with old key  {rel}")
        except InvalidToken:
            print(f"   ❌ FAIL  {rel}  — not decryptable with the old key")
            ok = False
        except OSError as exc:
            print(f"   ❌ FAIL  {rel}  — {exc}")
            ok = False
    return plaintexts if ok else None


def delete_json_files(json_files: list[Path], *, apply: bool) -> None:
    if not json_files:
        print("   ✅ No plaintext .json files found in config/ — clean.")
        return
    for path in json_files:
        rel = path.relative_to(PROJECT_ROOT)
        if apply:
            backup = path.with_suffix(path.suffix + BACKUP_SUFFIX)
            shutil.copy2(path, backup)
            path.unlink()
            print(f"   🗑️  DELETED  {rel}  (backup: {backup.name})")
        else:
            print(f"   🔍 DRY-RUN  {rel}  — would delete")


# ── Read-only: list / dump the encrypted config files ─────────────────────────
_SECRET_NAME = r"api[_-]?key|token|secret|passw(?:or)?d|private[_-]?key|credential"
_SECRET_KEY_RE = re.compile(_SECRET_NAME, re.IGNORECASE)
_SECRET_LINE_RE = re.compile(rf"^(\s*[\w.-]*(?:{_SECRET_NAME})[\w.-]*\s*[:=]\s*)(\S.*)$", re.IGNORECASE | re.MULTILINE)


def decrypt_keys(blob: dict[str, str] | None) -> list[tuple[str, Fernet]]:
    """Keys to try, newest first: the current key, then the one kept from the last rotation."""
    keys: list[tuple[str, Fernet]] = []
    candidates = []
    if blob:
        candidates += [("current key", blob.get("ENCRYPTION_KEY")), ("previous key", blob.get(PREVIOUS_KEY_FIELD))]
    if not any(k for _, k in candidates):
        candidates = [(".env key", load_old_key(blob))]   # exits if there is no key anywhere
    for label, key in candidates:
        if not key:
            continue
        try:
            keys.append((label, Fernet(key.encode())))
        except ValueError:
            print(f"⚠️  The {label} is not a valid Fernet key - skipping it.", file=sys.stderr)
    if not keys:
        sys.exit("❌ No usable encryption key found.")
    return keys


def decrypt_with_any(path: Path, keys: list[tuple[str, Fernet]]) -> tuple[bytes | None, str]:
    token = path.read_bytes()
    for label, fernet in keys:
        try:
            return fernet.decrypt(token), label
        except InvalidToken:
            continue
    return None, ""


def _mask(value) -> str:
    try:
        return vault._mask_value(str(value))
    except Exception:
        return "***"


def _redact_obj(obj):
    if isinstance(obj, dict):
        return {k: (_mask(v) if _SECRET_KEY_RE.search(str(k)) and isinstance(v, (str, int)) else _redact_obj(v))
                for k, v in obj.items()}
    if isinstance(obj, list):
        return [_redact_obj(i) for i in obj]
    return obj


def render_plaintext(data: bytes, redact: bool) -> tuple[str, str]:
    """(kind, text): JSON is pretty-printed, other text kept as-is, binary shown as base64."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return "binary/base64", base64.b64encode(data).decode()
    try:
        obj = json.loads(text)
    except ValueError:
        if redact:
            text = _SECRET_LINE_RE.sub(lambda m: m.group(1) + _mask(m.group(2).strip().strip("'\"")), text)
        return "text", text
    if redact:
        obj = _redact_obj(obj)
    return "json", json.dumps(obj, indent=2, ensure_ascii=False)


def select_enc_files(patterns: list[str] | None) -> list[Path]:
    """All config/*.enc, or only those whose name contains / glob-matches any pattern."""
    files = discover_enc_files()
    if not patterns:
        return files
    pats = [p.lower() for p in patterns]
    return [f for f in files if any(p in f.name.lower() or fnmatch.fnmatch(f.name.lower(), p) for p in pats)]


def _vault_keys_quiet() -> list[tuple[str, Fernet]]:
    open_vault(out=sys.stderr)
    try:
        blob = read_vault_blob()
    except Exception as exc:
        sys.exit(f"❌ Could not read the vault entry: {exc}")
    return decrypt_keys(blob)


def list_enc_files() -> None:
    """Read-only: every config/*.enc with its size and whether it decrypts."""
    keys = _vault_keys_quiet()
    print(f"\n📂 Encrypted files in {CONFIG_DIR.relative_to(PROJECT_ROOT)}/:")
    for path in discover_enc_files():
        data, used = decrypt_with_any(path, keys)
        status = f"✅ decrypts ({used})" if data is not None else "❌ cannot decrypt with any known key"
        print(f"   {path.name:40} {path.stat().st_size:>9} bytes   {status}")


def dump_enc_files(patterns: list[str] | None, redact: bool) -> None:
    """Read-only: print the DECRYPTED content of config/*.enc so it can be copied or shared.
    Status messages go to stderr; only the BEGIN/END-delimited content goes to stdout."""
    keys = _vault_keys_quiet()
    files = select_enc_files(patterns)
    if not files:
        names = ", ".join(f.name for f in discover_enc_files())
        sys.exit(f"❌ No config/*.enc file matches {patterns}. Available: {names}")

    err = sys.stderr
    print(f"📤 Decrypting {len(files)} file(s) (read-only - nothing is modified)"
          f"{' · secret-looking values masked' if redact else ''}", file=err)
    failures = 0
    for path in files:
        rel = path.relative_to(PROJECT_ROOT)
        data, used = decrypt_with_any(path, keys)
        if data is None:
            print(f"❌ {rel}: cannot decrypt with any known key", file=err)
            failures += 1
            continue
        kind, text = render_plaintext(data, redact)
        note = "" if used == keys[0][0] else f", decrypted with the {used}"
        print(f"===== BEGIN {rel} ({kind}, {len(data)} bytes{note}) =====")
        print(text)
        print(f"===== END {rel} =====\n")
    print("⚠️  This is PLAINTEXT. Read it before sharing: prompts and templates are fine, but "
          "remove anything that looks like a key, token, password or personal data.", file=err)
    if not redact:
        print("   (add --redact to mask values of keys named *key / *token / *secret / *password)", file=err)
    if failures:
        sys.exit(1)


# ── The rotation itself ───────────────────────────────────────────────────────
def apply_rotation(plaintexts: dict[Path, bytes], original_blob: dict[str, str] | None,
                   old_key: str, new_key: str) -> None:
    """Backups → vault write + read-back → atomic file rewrite → verification,
    with automatic rollback of both files and vault on any failure."""
    new_fernet = Fernet(new_key.encode())
    backups: dict[Path, Path] = {}
    vault_written = False

    new_blob = dict(original_blob or {})
    new_blob["ENCRYPTION_KEY"] = new_key
    # Keep the old key so the .bak files stay decryptable until you delete them.
    new_blob[PREVIOUS_KEY_FIELD] = old_key
    # PROMPT_ENCRYPTION_KEY is retired (every file uses ENCRYPTION_KEY); drop any leftover
    # so a stale copy of the old key doesn't sit in the vault.
    new_blob.pop("PROMPT_ENCRYPTION_KEY", None)

    def rollback(reason: str) -> None:
        print(f"   ⚠️  {reason} — rolling back...")
        for path, backup in backups.items():
            try:
                shutil.copy2(backup, path)
            except Exception as exc:
                print(f"   ❌ could not restore {path.name} from {backup.name}: {exc}")
        if vault_written:
            try:
                restore_vault_blob(original_blob)
            except Exception as exc:
                print(f"   ❌ could not restore the vault entry: {exc}\n"
                      f"      The previous key is still in your .bak files' source; do not delete them.")
        print("   ↩️  Rollback finished.")

    try:
        for path in plaintexts:
            backup = path.with_suffix(path.suffix + BACKUP_SUFFIX)
            shutil.copy2(path, backup)
            backups[path] = backup

        write_vault_blob(new_blob)
        vault_written = True
        stored = read_vault_blob()
        if not stored or stored.get("ENCRYPTION_KEY") != new_key:
            raise RuntimeError("vault read-back does not match the new key")
        print(f"   ✅ Vault updated and read back ({vault.SERVICE_NAME}/{vault.VAULT_ENTRY}); other fields preserved.")

        for path, plaintext in plaintexts.items():
            atomic_write(path, new_fernet.encrypt(plaintext))
            print(f"   ✅ REKEYED  {path.relative_to(PROJECT_ROOT)}")

        # End-to-end check using the key as the agent will read it from the vault.
        verify_fernet = Fernet(stored["ENCRYPTION_KEY"].encode())
        for path, plaintext in plaintexts.items():
            if verify_fernet.decrypt(path.read_bytes()) != plaintext:
                raise RuntimeError(f"verification mismatch for {path.name}")
        print("   ✅ Verified: every file decrypts with the key now stored in the vault.")
    except Exception as exc:
        rollback(f"Rotation failed: {exc}")
        sys.exit(f"❌ Rotation aborted; nothing was changed. ({exc})")


def main() -> None:
    parser = argparse.ArgumentParser(description="Rotate ENCRYPTION_KEY in the unified secrets vault.")
    parser.add_argument("--apply", action="store_true", help="Apply changes to disk and vault")
    parser.add_argument("--show", action="store_true", help="Show vault contents: encryption keys in full, other secrets masked")
    parser.add_argument("--list-enc", action="store_true",
                        help="List config/*.enc files and whether they decrypt (read-only)")
    parser.add_argument("--dump", nargs="*", metavar="PATTERN",
                        help="Print DECRYPTED config/*.enc files (read-only). Optional PATTERN(s) select files by "
                             "name, e.g. --dump bank")
    parser.add_argument("--redact", action="store_true",
                        help="With --dump: mask values of keys named like key/token/secret/password")
    args = parser.parse_args()

    read_only = args.show or args.list_enc or args.dump is not None
    if read_only and args.apply:
        parser.error("--apply cannot be combined with --show / --list-enc / --dump (those are read-only)")
    if args.redact and args.dump is None:
        parser.error("--redact only applies to --dump")

    if args.show:
        show_vault_contents()
        return
    if args.list_enc:
        list_enc_files()
        return
    if args.dump is not None:
        dump_enc_files(args.dump, args.redact)
        return

    apply = args.apply
    enc_files = discover_enc_files()
    json_files = discover_json_files()

    print("=" * 60)
    print("🔄 ENCRYPTION KEY ROTATION (shared secrets_vault)")
    print(f"   Mode   : {'APPLY ⚡' if apply else 'DRY-RUN 🔍'}")
    print("=" * 60)

    if apply:
        running = agent_running()
        if running:
            sys.exit("❌ The agent is running (it holds the old key in memory). Stop it first, then re-run.")
        if running is None:
            print("⚠️  Could not check whether the agent is running - make sure it is stopped.")

    open_vault()
    try:
        original_blob = read_vault_blob()
    except Exception as exc:
        sys.exit(f"❌ Could not read the vault entry ({exc}). Aborting so other credentials aren't overwritten.")
    if original_blob is None:
        print("ℹ️  Vault entry doesn't exist yet - it will be created.")

    old_key = load_old_key(original_blob)
    try:
        old_fernet = Fernet(old_key.encode())
    except ValueError:
        sys.exit("❌ The current ENCRYPTION_KEY is not a valid Fernet key.")

    print(f"\n📂 Checking {len(enc_files)} encrypted file(s) with the old key:")
    plaintexts = decrypt_all(enc_files, old_fernet)
    if plaintexts is None:
        sys.exit("❌ Aborting before any change: not every file decrypts with the current key.")

    new_key = Fernet.generate_key().decode()

    print()
    if apply:
        apply_rotation(plaintexts, original_blob, old_key, new_key)
    else:
        print(f"   🔍 DRY-RUN  would update vault entry {vault.SERVICE_NAME}/{vault.VAULT_ENTRY}: "
              f"ENCRYPTION_KEY, drop retired PROMPT_ENCRYPTION_KEY, keep old key as {PREVIOUS_KEY_FIELD}")
        print(f"   🔍 DRY-RUN  would re-encrypt {len(enc_files)} file(s)")

    print()
    delete_json_files(json_files, apply=apply)

    print("=" * 60)
    if apply:
        print("✅ Key rotation complete and verified.")
        print(f"   Backups (*{BACKUP_SUFFIX}) are in config/. The old key is kept in the vault as "
              f"{PREVIOUS_KEY_FIELD}.\n   Once the agent starts fine, delete the backups (the .json ones "
              f"contain plaintext) and the {PREVIOUS_KEY_FIELD} entry.")
    else:
        print("✅ Dry-run complete. Re-run with --apply to rotate.")
    print("=" * 60)


if __name__ == "__main__":
    main()
