"""Single persistence boundary for local learning data, never credentials."""
from __future__ import annotations

import json
import logging
import os
import sqlite3
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from typing import Any, Iterator, Literal

from utils.runtime_paths import resolve_memory_path

logger = logging.getLogger(__name__)

MemoryKind = Literal[
    "rules", "rule_stats", "feedback", "senders", "patterns", "pattern_stats",
    "observations", "templates", "learner_stats", "examples", "trust", "generated",
]
Records = dict[str, dict[str, Any]]
_KINDS = frozenset({
    "rules", "rule_stats", "feedback", "senders", "patterns", "pattern_stats",
    "observations", "templates", "learner_stats", "examples", "trust", "generated",
})
_SCHEMA_VERSION = 1


class MemoryStoreError(RuntimeError):
    """Learning storage could not be read or committed."""


class MemoryStore:
    """Account-scoped records; all read/modify/write operations are serialized.

    JSON payloads retain the existing matching fields. Identity and scope live
    in indexed SQL columns so future schema changes have one implementation owner.
    No legacy files are imported, modified, or deleted.
    """

    def __init__(self, path: Path | None = None, *, account_id: str = "profile", read_only: bool = False):
        if not account_id.strip():
            raise ValueError("Memory account scope must not be empty")
        self.path = path if path is not None else resolve_memory_path()
        self.account_id = account_id
        self.read_only = read_only
        if read_only:
            if not self.path.is_file():
                raise MemoryStoreError(f"Learning storage does not exist: {self.path}")
            with self._connection() as connection:
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                if version != _SCHEMA_VERSION:
                    raise MemoryStoreError(f"Unsupported learning schema version: {version}")
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        except OSError as exc:
            raise MemoryStoreError(f"Cannot create learning storage: {self.path}") from exc
        else:
            os.close(fd)
        with self._connection() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("BEGIN IMMEDIATE")
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, _SCHEMA_VERSION):
                raise MemoryStoreError(f"Unsupported learning schema version: {version}")
            if version == 0:
                connection.execute("""
                    CREATE TABLE memory_records (
                        account_id TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        record_id TEXT NOT NULL,
                        payload TEXT NOT NULL,
                        PRIMARY KEY (account_id, kind, record_id)
                    )
                """)
                connection.execute(f"PRAGMA user_version={_SCHEMA_VERSION}")
            connection.commit()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = None
        try:
            if self.read_only:
                connection = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=15)
            else:
                connection = sqlite3.connect(self.path, timeout=15)
            connection.execute("PRAGMA foreign_keys=ON")
            yield connection
        except (sqlite3.Error, OSError, ValueError, TypeError) as exc:
            logger.error("Learning storage operation failed at %s: %s", self.path, exc)
            raise MemoryStoreError(f"Learning storage operation failed: {self.path}: {exc}") from exc
        finally:
            if connection is not None:
                connection.close()

    @staticmethod
    def _validate_kind(kind: MemoryKind) -> None:
        if kind not in _KINDS:
            raise ValueError(f"Unknown learning record kind: {kind}")

    def _read(self, connection: sqlite3.Connection, kind: MemoryKind) -> Records:
        rows = connection.execute(
            "SELECT record_id, payload FROM memory_records WHERE account_id=? AND kind=? ORDER BY rowid",
            (self.account_id, kind),
        )
        records = {}
        for key, payload in rows:
            value = json.loads(payload)
            if not isinstance(value, dict):
                raise MemoryStoreError(f"Invalid {kind} learning record: {key}")
            records[key] = value
        return records

    def read(self, kind: MemoryKind) -> Records:
        self._validate_kind(kind)
        with self._connection() as connection:
            return self._read(connection, kind)

    def read_many(self, *kinds: MemoryKind) -> dict[MemoryKind, Records]:
        """Read several record groups from the same SQLite snapshot."""
        if not kinds or len(set(kinds)) != len(kinds):
            raise ValueError("Specify distinct learning record kinds")
        for kind in kinds:
            self._validate_kind(kind)
        with self._connection() as connection:
            connection.execute("BEGIN")
            return {kind: self._read(connection, kind) for kind in kinds}

    @contextmanager
    def edit(self, *kinds: MemoryKind) -> Iterator[dict[MemoryKind, Records]]:
        """Commit selected record groups together, or roll back on any error."""
        if self.read_only:
            raise MemoryStoreError("Cannot edit read-only learning storage")
        if not kinds or len(set(kinds)) != len(kinds):
            raise ValueError("Specify distinct learning record kinds")
        for kind in kinds:
            self._validate_kind(kind)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            snapshots = {kind: self._read(connection, kind) for kind in kinds}
            groups = deepcopy(snapshots)
            yield groups
            for kind in kinds:
                for key, value in groups[kind].items():
                    if not isinstance(key, str) or not key or not isinstance(value, dict):
                        raise MemoryStoreError(f"Invalid {kind} learning record")
                if snapshots[kind] == groups[kind]:
                    continue
                removed = snapshots[kind].keys() - groups[kind].keys()
                connection.executemany(
                    "DELETE FROM memory_records WHERE account_id=? AND kind=? AND record_id=?",
                    [(self.account_id, kind, key) for key in removed],
                )
                connection.executemany(
                    """INSERT INTO memory_records(account_id, kind, record_id, payload)
                       VALUES (?, ?, ?, ?)
                       ON CONFLICT(account_id, kind, record_id)
                       DO UPDATE SET payload=excluded.payload""",
                    [
                        (self.account_id, kind, key, json.dumps(value, ensure_ascii=False, allow_nan=False))
                        for key, value in groups[kind].items()
                        if key not in snapshots[kind] or value != snapshots[kind][key]
                    ],
                )
            connection.commit()

    def clear(self, *kinds: MemoryKind) -> None:
        with self.edit(*kinds) as groups:
            for records in groups.values():
                records.clear()

    def backup(self, destination: Path) -> None:
        """Create a consistent snapshot including committed WAL data."""
        if destination.resolve() == self.path.resolve():
            raise ValueError("Backup destination must differ from the learning database")
        try:
            fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except OSError as exc:
            raise MemoryStoreError(f"Cannot create learning backup: {destination}") from exc
        os.close(fd)
        try:
            with self._connection() as source:
                target = sqlite3.connect(destination)
                try:
                    source.backup(target)
                finally:
                    target.close()
        except (MemoryStoreError, sqlite3.Error) as exc:
            destination.unlink()
            raise MemoryStoreError(f"Cannot back up learning storage: {destination}") from exc
