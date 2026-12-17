"""Thread/process locking for individual profile files."""
from contextlib import contextmanager
import os
from pathlib import Path
import threading
from typing import Iterator

_registry_lock = threading.Lock()
_locks: dict[Path, threading.RLock] = {}

def lock_stream(stream, *, blocking: bool = True) -> None:
    if os.name == "nt":
        import msvcrt
        stream.seek(0)
        if not stream.read(1):
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))


@contextmanager
def profile_file_lock(path: Path) -> Iterator[None]:
    path = path.resolve()
    with _registry_lock:
        lock = _locks.setdefault(path, threading.RLock())
    with lock:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(descriptor, "r+b") as output:
            lock_stream(output)
            try:
                yield
            finally:
                if os.name == "nt":
                    import msvcrt
                    output.seek(0)
                    msvcrt.locking(output.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(output.fileno(), fcntl.LOCK_UN)
