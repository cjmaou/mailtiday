"""Thread/process locking for individual profile files."""
from contextlib import contextmanager
import os
from pathlib import Path
import threading
from typing import Iterator

_registry_lock = threading.Lock()
_locks: dict[Path, threading.RLock] = {}


@contextmanager
def profile_file_lock(path: Path) -> Iterator[None]:
    path = path.resolve()
    with _registry_lock:
        lock = _locks.setdefault(path, threading.RLock())
    with lock:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(descriptor, "r+b") as output:
            if os.name == "nt":
                import msvcrt
                output.write(b"0")
                output.flush()
                output.seek(0)
                msvcrt.locking(output.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(output.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                if os.name == "nt":
                    output.seek(0)
                    msvcrt.locking(output.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(output.fileno(), fcntl.LOCK_UN)
