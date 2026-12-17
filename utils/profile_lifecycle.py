"""Profile ownership, live-process leases and explicitly confirmed removal."""
from __future__ import annotations

import atexit
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
import threading
from typing import BinaryIO, Iterator
import uuid

from utils.file_lock import lock_stream, profile_file_lock

MARKER = ".mailtiday-profile"
_leases: dict[Path, tuple[Path, BinaryIO]] = {}
_lease_lock = threading.RLock()


class ProfileError(RuntimeError):
    pass


def _ledger(root: Path) -> Path:
    digest = hashlib.sha256(str(root).encode()).hexdigest()
    return (Path.home() / ".cache" / "mailtiday" / "profile-leases" / digest).resolve()


def _target(path: Path) -> Path:
    absolute = path.expanduser().absolute()
    for part in (absolute, *absolute.parents):
        if part.is_symlink() or part.is_junction():
            raise ProfileError("Refusing a profile path redirected by a symlink or junction.")
    root = absolute.resolve()
    home = Path.home().resolve()
    workspace = Path(__file__).resolve().parents[1]
    forbidden = {
        Path("/"), home, *home.parents, workspace, *workspace.parents,
        Path.cwd().resolve(), *Path.cwd().resolve().parents,
        Path(tempfile.gettempdir()).resolve(),
        *(Path(value) for value in ("/etc", "/usr", "/var", "/opt", "/mnt", "/media", "/run", "/home")),
    }
    if (root in forbidden or root.is_mount() or root in _ledger(root).parents
            or (root / ".git").exists()):
        raise ProfileError("Refusing a broad, home, workspace, install, cache-ledger or repository directory.")
    return root


def _read_marker(root: Path) -> dict:
    marker = root / MARKER
    try:
        if marker.is_symlink() or not marker.is_file() or marker.stat().st_size > 4096:
            raise ValueError("invalid marker")
        value = json.loads(marker.read_text(encoding="utf-8"))
        if (not isinstance(value, dict) or set(value) != {"v", "root", "state"}
                or type(value["v"]) is not int or value["v"] != 1
                or value["root"] != str(root) or value["state"] not in ("ready", "wiping")):
            raise ValueError("invalid marker")
        return value
    except (OSError, ValueError, TypeError) as exc:
        raise ProfileError("Not a recognized dedicated MailTiday profile; no data was removed.") from exc


def _write_marker(root: Path, state: str) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, delete=False) as output:
            temporary = Path(output.name)
            json.dump({"v": 1, "root": str(root), "state": state}, output)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, root / MARKER)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def register_profile(root: Path) -> None:
    """Only new/empty directories are adopted; upgrades never claim unrelated files."""
    root = root.resolve()
    marker = root / MARKER
    if marker.exists() or marker.is_symlink():
        if _read_marker(root)["state"] == "wiping":
            raise ProfileError(f"An earlier wipe is incomplete. Retry --full-wipe {root} before starting.")
        return
    if root.exists() and any(root.iterdir()):
        return
    # Unsafe data overrides can still be read by old workflows, but never gain wipe ownership.
    try:
        _target(root)
    except ProfileError:
        return
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    _write_marker(root, "ready")


def release_profile(root: Path) -> None:
    with _lease_lock:
        entry = _leases.pop(root.resolve(), None)
        if entry is not None:
            path, stream = entry
            stream.close()
            path.unlink(missing_ok=True)


def _check_idle(root: Path) -> None:
    for path in _ledger(root).glob("*.lease"):
        if path.is_symlink() or not path.is_file():
            raise ProfileError("Invalid process lease; cannot safely verify that the profile is idle.")
        with path.open("r+b") as stream:
            try:
                lock_stream(stream, blocking=False)
            except OSError as exc:
                raise ProfileError("Stop all MailTiday agents, services and MCP children before wiping this profile.") from exc
        path.unlink()


def ensure_profile_access(root: Path) -> None:
    root = root.resolve()
    with _lease_lock:
        if root in _leases:
            return
        with profile_file_lock(_ledger(root) / "guard.lock"):
            path = _ledger(root) / f"{os.getpid()}-{uuid.uuid4().hex}.lease"
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
            stream = os.fdopen(descriptor, "r+b")
            try:
                lock_stream(stream, blocking=False)
                register_profile(root)
            except (OSError, ProfileError):
                stream.close()
                path.unlink(missing_ok=True)
                raise
            _leases[root] = (path, stream)


@atexit.register
def _release_all() -> None:
    for root in list(_leases):
        release_profile(root)


def _check_tree(root: Path) -> None:
    for directory, names, _ in os.walk(root, followlinks=False):
        for name in names:
            child = Path(directory) / name
            if not child.is_symlink() and (child.is_mount() or child.is_junction()):
                raise ProfileError("Refusing a profile containing a mounted directory or junction.")


@contextmanager
def _idle_profile(root: Path) -> Iterator[None]:
    with profile_file_lock(_ledger(root) / "guard.lock"):
        _check_idle(root)
        yield


def full_wipe(path: Path, confirmation: str) -> None:
    root = _target(path)
    if confirmation != f"DELETE {root}":
        raise ProfileError("Full wipe was not confirmed; no data was removed.")
    with _idle_profile(root):
        _read_marker(root)
        _check_tree(root)
        identity = root.stat()
        from utils.secrets_vault import prepare_profile_secret_removal
        remove_secrets = prepare_profile_secret_removal(root)
        current = root.stat()
        if _target(path) != root or (current.st_dev, current.st_ino) != (identity.st_dev, identity.st_ino):
            raise ProfileError("Profile changed during confirmation; no data was removed.")
        _write_marker(root, "wiping")
        protected = {MARKER, "accounts.json", ".trial_state", ".free_usage"}
        try:
            for child in root.iterdir():
                if child.name in protected:
                    continue
                mode = child.lstat().st_mode
                if stat.S_ISDIR(mode):
                    shutil.rmtree(child)
                else:
                    child.unlink()
            remove_secrets()
            for name in protected - {MARKER}:
                child = root / name
                if child.is_dir() and not child.is_symlink():
                    raise ProfileError(f"Expected a profile state file, not a directory: {name}")
                child.unlink(missing_ok=True)
            (root / MARKER).unlink()
            try:
                root.rmdir()
            except OSError:
                _write_marker(root, "wiping")
                raise
        except (OSError, RuntimeError) as exc:
            raise ProfileError(
                "Full wipe is incomplete. Retry the same --full-wipe command or restore your backup; "
                "do not start the agent with partially removed data."
            ) from exc


def confirm_full_wipe(path: Path) -> bool:
    root = _target(path)
    _read_marker(root)
    print(f"PERMANENT FULL WIPE: {root}")
    print("Back up/export learning and save any Pro license before continuing.")
    print("This deletes ALL files inside this profile, including learning, configuration, cached models and trial state.")
    print("It also removes this profile's trial HMAC/Free quota keys and active managed Gmail credentials.")
    print("A subsequent clean launch can start a new 30-day trial. This is not offline anti-reset protection.")
    print("External configured files, legacy/shared vault entries and other profiles are NOT deleted.")
    expected = f"DELETE {root}"
    try:
        answer = input(f"Type exactly '{expected}' to continue, or Enter to cancel: ")
    except (EOFError, KeyboardInterrupt):
        print("\nFull wipe canceled; no data was removed.")
        return False
    if answer != expected:
        print("Full wipe canceled; no data was removed.")
        return False
    full_wipe(path, answer)
    print(f"Full wipe completed: {root}")
    return True
