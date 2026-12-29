from __future__ import annotations
"""Persistent, account-scoped processing state for unread mail.

The tracker deliberately does not expire completed records automatically: an
unread message may remain in the mailbox indefinitely, and forgetting it would
cause the classifier/LLM to run again. The old ``emails`` JSON field remains for
backwards compatibility with the previous ID-only tracker API.
"""

import hashlib
import json
import logging
import os
import time
from pathlib import Path
from threading import RLock
from typing import Any, Dict, Optional

from gmail.settings import get_settings
from utils.file_lock import profile_file_lock

logger = logging.getLogger(__name__)


class ProcessedEmailTracker:
    """Track processing lifecycle using mailbox + folder + UIDVALIDITY + UID."""

    PROCESSING_LEASE_SECONDS = 15 * 60
    RETRY_DELAYS_SECONDS = (60, 5 * 60, 30 * 60)
    MAX_ATTEMPTS = len(RETRY_DELAYS_SECONDS)
    TERMINAL_STATES = {"done", "waiting_review"}

    def __init__(self, retention_days: int = 7, cache_file: Path | None = None):
        settings = get_settings()
        self.cache_file = Path(cache_file or settings.processed_emails)
        # Retained as a compatibility attribute; automatic cleanup is disabled.
        self.retention_days = retention_days
        self._lock = RLock()
        self._entries: Dict[str, Dict[str, Any]] = {}
        self._legacy_emails: Dict[str, str] = {}
        self._load()

    @staticmethod
    def _key(account: str, folder: str, uidvalidity: str, uid: str) -> str:
        identity = json.dumps(
            [str(account).casefold(), str(folder), str(uidvalidity or ""), str(uid)],
            ensure_ascii=True, separators=(",", ":"),
        )
        return hashlib.sha256(identity.encode("utf-8")).hexdigest()

    def _read_disk(self) -> tuple[Dict[str, Dict[str, Any]], Dict[str, str]]:
        if not self.cache_file.exists():
            return {}, {}
        try:
            with self.cache_file.open("r", encoding="utf-8") as stream:
                document = json.load(stream)
            if not isinstance(document, dict):
                raise ValueError("tracker root must be a JSON object")
            entries = document.get("entries", {})
            legacy = document.get("emails", {})
            if not isinstance(entries, dict) or not isinstance(legacy, dict):
                raise ValueError("tracker entries must be JSON objects")
            return (
                {str(key): value for key, value in entries.items() if isinstance(value, dict)},
                {str(key): str(value) for key, value in legacy.items()},
            )
        except (OSError, ValueError, TypeError) as exc:
            # Do not silently replace a damaged tracker: doing so would turn every
            # unread email into a candidate for duplicate LLM processing.
            raise RuntimeError(f"Could not safely read email processing tracker {self.cache_file}") from exc

    def _load(self) -> None:
        with self._lock:
            self._entries, self._legacy_emails = self._read_disk()

    def _save(self) -> None:
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        temp = self.cache_file.with_suffix(self.cache_file.suffix + ".tmp")
        try:
            with temp.open("w", encoding="utf-8") as stream:
                json.dump({
                    "version": 2,
                    "entries": self._entries,
                    "emails": self._legacy_emails,
                }, stream, ensure_ascii=True, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, self.cache_file)
        except Exception:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def _locked_refresh(self):
        """Refresh from disk while the caller holds both locks."""
        self._entries, self._legacy_emails = self._read_disk()

    def _record_key(self, account: str, email_id: str, folder: str, uidvalidity: str) -> str:
        if not account:
            raise ValueError("An account identity is required for tracker operations")
        if not email_id:
            raise ValueError("An email UID is required for tracker operations")
        return self._key(account, folder, uidvalidity, email_id)

    def should_process(
        self, account: str, email_id: str, *, folder: str = "INBOX",
        uidvalidity: str = "", now: float | None = None,
    ) -> bool:
        """Return whether this email is new or eligible for a scheduled retry."""
        key = self._record_key(account, email_id, folder, uidvalidity)
        now = time.time() if now is None else now
        with self._lock, profile_file_lock(self.cache_file.with_suffix(self.cache_file.suffix + ".lock")):
            self._locked_refresh()
            entry = self._entries.get(key)
            if entry is None:
                return True
            state = entry.get("state")
            attempts = int(entry.get("attempts", 0))
            if state in self.TERMINAL_STATES:
                return False
            if state == "processing":
                if float(entry.get("lease_until", 0)) > now:
                    return False
                if attempts >= self.MAX_ATTEMPTS:
                    entry.update(state="waiting_review", updated_at=now, lease_until=0)
                    self._entries[key] = entry
                    self._save()
                    return False
                return True
            if state == "failed":
                if attempts >= self.MAX_ATTEMPTS:
                    entry.update(state="waiting_review", updated_at=now, next_retry_at=0)
                    self._entries[key] = entry
                    self._save()
                    return False
                return float(entry.get("next_retry_at", 0)) <= now
            if attempts >= self.MAX_ATTEMPTS:
                entry.update(state="waiting_review", updated_at=now, next_retry_at=0, lease_until=0)
                self._entries[key] = entry
                self._save()
                return False
            return True

    def claim(
        self, account: str, email_id: str, *, folder: str = "INBOX",
        uidvalidity: str = "", now: float | None = None, force: bool = False,
    ) -> bool:
        """Atomically claim work; force permits explicit reprocessing of terminal records.

        A live processing lease is never overridden, even for a forced reprocess.
        """
        key = self._record_key(account, email_id, folder, uidvalidity)
        now = time.time() if now is None else now
        with self._lock, profile_file_lock(self.cache_file.with_suffix(self.cache_file.suffix + ".lock")):
            self._locked_refresh()
            entry = self._entries.get(key, {})
            state = entry.get("state")
            attempts = int(entry.get("attempts", 0))
            if state in self.TERMINAL_STATES and not force:
                return False
            if state == "processing" and float(entry.get("lease_until", 0)) > now:
                return False
            if state == "failed" and float(entry.get("next_retry_at", 0)) > now and not force:
                return False
            if attempts >= self.MAX_ATTEMPTS and not force:
                entry.update(state="waiting_review", updated_at=now, next_retry_at=0)
                self._entries[key] = entry
                self._save()
                return False

            attempts += 1
            self._entries[key] = {
                "account": str(account), "folder": str(folder),
                "uidvalidity": str(uidvalidity or ""), "uid": str(email_id),
                "state": "processing", "attempts": attempts,
                "started_at": now, "updated_at": now,
                "lease_until": now + self.PROCESSING_LEASE_SECONDS,
                "next_retry_at": 0,
            }
            self._save()
            return True

    def finish(
        self, account: str, email_id: str, state: str, *, folder: str = "INBOX",
        uidvalidity: str = "", now: float | None = None,
    ) -> None:
        """Set a claimed message to done, waiting_review, or failed."""
        if state not in {"done", "waiting_review", "failed"}:
            raise ValueError(f"Unsupported processing state: {state}")
        key = self._record_key(account, email_id, folder, uidvalidity)
        now = time.time() if now is None else now
        with self._lock, profile_file_lock(self.cache_file.with_suffix(self.cache_file.suffix + ".lock")):
            self._locked_refresh()
            entry = self._entries.get(key, {
                "account": str(account), "folder": str(folder),
                "uidvalidity": str(uidvalidity or ""), "uid": str(email_id),
                "attempts": 1,
            })
            attempts = int(entry.get("attempts", 1))
            if state == "failed":
                if attempts >= self.MAX_ATTEMPTS:
                    state = "waiting_review"
                    next_retry = 0
                else:
                    next_retry = now + self.RETRY_DELAYS_SECONDS[min(attempts - 1, len(self.RETRY_DELAYS_SECONDS) - 1)]
            else:
                next_retry = 0
            entry.update(
                state=state, updated_at=now, lease_until=0,
                next_retry_at=next_retry,
            )
            self._entries[key] = entry
            self._save()
        logger.info("Email processing state set: account=%s uid=%s state=%s attempts=%d",
                    account, email_id, state, attempts)

    def mark_done(self, account: str, email_id: str, **scope) -> None:
        self.finish(account, email_id, "done", **scope)

    def mark_waiting_review(self, account: str, email_id: str, **scope) -> None:
        self.finish(account, email_id, "waiting_review", **scope)

    def mark_failed(self, account: str, email_id: str, **scope) -> None:
        self.finish(account, email_id, "failed", **scope)

    def requeue(self, account: str, email_id: str, *, folder: str = "INBOX", uidvalidity: str = "") -> None:
        """Explicitly allow a human-requested reprocessing of an email."""
        key = self._record_key(account, email_id, folder, uidvalidity)
        with self._lock, profile_file_lock(self.cache_file.with_suffix(self.cache_file.suffix + ".lock")):
            self._locked_refresh()
            self._entries.pop(key, None)
            self._save()

    # Compatibility with the original ID-only tracker API.
    def is_processed(self, email_id: str) -> bool:
        email_id = str(email_id)
        with self._lock, profile_file_lock(self.cache_file.with_suffix(self.cache_file.suffix + ".lock")):
            self._locked_refresh()
            return email_id in self._legacy_emails

    def mark_processed(self, email_id: str) -> None:
        with self._lock, profile_file_lock(self.cache_file.with_suffix(self.cache_file.suffix + ".lock")):
            self._locked_refresh()
            self._legacy_emails[str(email_id)] = str(int(time.time()))
            self._save()

    def mark_processed_batch(self, email_ids: list[str]) -> None:
        for email_id in email_ids:
            self.mark_processed(email_id)

    def mark_unprocessed(self, email_id: str) -> None:
        with self._lock, profile_file_lock(self.cache_file.with_suffix(self.cache_file.suffix + ".lock")):
            self._locked_refresh()
            self._legacy_emails.pop(str(email_id), None)
            self._save()

    def get_processed_count(self) -> int:
        with self._lock, profile_file_lock(self.cache_file.with_suffix(self.cache_file.suffix + ".lock")):
            self._locked_refresh()
            return sum(entry.get("state") in self.TERMINAL_STATES for entry in self._entries.values()) + len(self._legacy_emails)

    def clear(self) -> None:
        with self._lock, profile_file_lock(self.cache_file.with_suffix(self.cache_file.suffix + ".lock")):
            self._entries.clear()
            self._legacy_emails.clear()
            self._save()

    def cleanup_old(self) -> int:
        """Do not prune automatically: unread messages may still need dedup state."""
        logger.info("Processed tracker cleanup skipped; terminal states are retained to prevent reprocessing unread mail.")
        return 0


_tracker: Optional[ProcessedEmailTracker] = None
_tracker_lock = RLock()


def get_processed_tracker() -> ProcessedEmailTracker:
    """Get or create the profile-wide processed-email tracker."""
    global _tracker
    with _tracker_lock:
        if _tracker is None:
            _tracker = ProcessedEmailTracker()
        return _tracker
