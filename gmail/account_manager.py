from __future__ import annotations
# gmail/account_manager.py

import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Dict, Any, Iterable, Optional, List, Set
from typing import TYPE_CHECKING
from .client_factory import get_gmail_clients, reset_gmail_clients   # in-process IMAP or MCP, see GMAIL_AGENT_TRANSPORT
from .gmail_orchestrator import UnifiedGmailAPI
from .review_queue import ReviewQueue

if TYPE_CHECKING:                       # only for annotations: keeps imap_client/keyring out of the agent process in MCP mode
    from .imap_client import GmailIMAPClient

try:
    from utils.privacy import mask_email
except ImportError:
    def mask_email(addr: str) -> str:
        if not addr or "@" not in addr:
            return "***"
        local, domain = addr.split("@", 1)
        if len(local) <= 2:
            masked_local = local[0] + "*" * max(len(local) - 1, 1)
        else:
            masked_local = local[0] + "*" * (len(local) - 2) + local[-1]
        return f"{masked_local}@{domain}"

logger = logging.getLogger(__name__)


class UnifiedTracker:
    """Unified file-based transaction tracking state wrapper."""
    @staticmethod
    def get_path() -> Path:
        base_path = Path.home() / ".gmail_agent" / "cache"
        base_path.mkdir(parents=True, exist_ok=True)
        return base_path / "tracker_email.json"

    MARKED_READ = "marked_read"
    KEPT_UNREAD = "kept_unread"
    REVIEWED = "reviewed"
    DONE = "done"

    _lock = threading.RLock()

    @classmethod
    def _key(cls, scope: str, msg_id: Any) -> str:
        return f"{scope}|{msg_id}" if scope else str(msg_id)

    @classmethod
    def _load(cls) -> Dict[str, Dict[str, Any]]:
        """Return the entries map ({key: {state, ts, seen}}); {} on any problem."""
        path = cls.get_path()
        try:
            if not path.exists() or path.stat().st_size == 0:
                return {}
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return {}
        if not isinstance(data, dict):
            return {}
        raw = data.get("emails", {})
        if not isinstance(raw, dict):
            return {}
        entries: Dict[str, Dict[str, Any]] = {}
        for k, v in raw.items():
            if isinstance(v, dict):
                entries[str(k)] = {
                    "state": v.get("state", cls.DONE),
                    "ts": v.get("ts", ""),
                    "seen": bool(v.get("seen", False)),
                }
            else:  # legacy: {id: timestamp}
                entries[str(k)] = {"state": cls.DONE, "ts": str(v), "seen": False}
        return entries

    @classmethod
    def _save(cls, entries: Dict[str, Dict[str, Any]]) -> None:
        path = cls.get_path()
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tracker_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"emails": entries}, f, indent=2)
            os.replace(tmp, path)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    @classmethod
    def reconcile(cls, scope: str, unread_ids: Iterable[Any], complete: bool = True) -> Set[str]:
        """Return the ids to process now; when the list is complete, mark tracked
        ids of this scope that are no longer unread as seen (so a later unread = redo)."""
        unread = [str(i) for i in unread_ids]
        unread_set = set(unread)
        with cls._lock:
            entries = cls._load()
            todo: Set[str] = set()
            for i in unread:
                entry = entries.get(cls._key(scope, i)) or entries.get(i)
                # The inbox wins: an email the agent marked read that is unread again was changed
                # by the user, so reprocess it. Only emails the agent deliberately left unread
                # (or the user reviewed) are skipped while they stay unread.
                if entry is None or entry.get("seen") or entry.get("state") == cls.MARKED_READ:
                    todo.add(i)
            if complete:
                prefix = f"{scope}|"
                changed = False
                for key, entry in entries.items():
                    if "|" in key:
                        if not key.startswith(prefix):
                            continue
                        msg_id = key[len(prefix):]
                    else:
                        msg_id = key
                    if msg_id not in unread_set and not entry.get("seen"):
                        entry["seen"] = True
                        changed = True
                if changed:
                    try:
                        cls._save(entries)
                    except Exception as e:
                        logger.error(f"Failed to write to tracker file: {e}")
            return todo

    @classmethod
    def record_results(cls, scope: str, items: Iterable[Dict[str, Any]]) -> None:
        now = str(int(time.time()))
        with cls._lock:
            entries = cls._load()
            count = 0
            for item in items or []:
                msg_id = item.get("id")
                if not msg_id:
                    continue
                msg_id = str(msg_id)
                keep = str(item.get("action", "")).upper() == "KEEP"
                entries[cls._key(scope, msg_id)] = {
                    "state": cls.KEPT_UNREAD if keep else cls.MARKED_READ,
                    "ts": now,
                    "seen": not keep,
                }
                if scope:
                    entries.pop(msg_id, None)
                count += 1
            if not count:
                return
            try:
                cls._save(entries)
                logger.info(f"📋 Recorded {count} email result(s) in unified tracker.")
            except Exception as e:
                logger.error(f"Failed to write to tracker file: {e}")

    @classmethod
    def mark_reviewed(cls, msg_id: Any, scope: str = "") -> None:
        msg_id = str(msg_id)
        with cls._lock:
            entries = cls._load()
            key = cls._key(scope, msg_id)
            if key not in entries and msg_id in entries:
                key = msg_id
            prev = entries.get(key) or {}
            # An email the agent already marked read is absent from UNSEEN, so a later "mark as
            # new" must still count as a redo even if no run happened in between.
            already_read = (prev.get("state") == cls.MARKED_READ) or (
                prev.get("state") == cls.REVIEWED and bool(prev.get("seen")))
            entries[key] = {"state": cls.REVIEWED, "ts": str(int(time.time())), "seen": already_read}
            try:
                cls._save(entries)
            except Exception as e:
                logger.error(f"Failed to write to tracker file: {e}")

    @classmethod
    def mark_processed_batch(cls, message_ids: list, scope: str = "") -> None:
        """Backward-compatible: record ids as read."""
        cls.record_results(scope, [{"id": i, "action": "READ"} for i in message_ids])


class _SingleAccountView:
    """Thin per-account adapter updated to respect tracker_email.json."""

    def __init__(self, manager: "GmailAccountManager", client: GmailIMAPClient):
        self._manager = manager
        self._client = client

    @property
    def service(self):
        return self

    def mark_as_tracked(self, msg_id: str, timestamp: str):
        UnifiedTracker.record_results(self._client.email, [{"id": str(msg_id), "action": "READ"}])

    def fetch_all_unread(self) -> List[Dict]:
        raw = self._client.fetch_all_unread() or []
        # A list capped by the MCP fetch limit cannot prove an email is no longer unread.
        try:
            limit = int(os.getenv("GMAIL_MCP_FETCH_LIMIT", "200"))
        except ValueError:
            limit = 200
        complete = len(raw) < limit
        ids = [str(m.get("id")) for m in raw if m.get("id")]
        todo = UnifiedTracker.reconcile(self._client.email, ids, complete)
        return [m for m in raw if str(m.get("id")) in todo]

    def mark_as_read(self, msg_id):
        UnifiedTracker.record_results(self._client.email, [{"id": str(msg_id), "action": "READ"}])
        return self._client.mark_as_read(msg_id)

    def mark_as_unread(self, msg_id):
        return self._client.mark_as_unread(msg_id)

    def __getattr__(self, name: str) -> Any:
        if self._client and hasattr(self._client, name):
            return getattr(self._client, name)
        if self._manager and hasattr(self._manager, name):
            return getattr(self._manager, name)
        raise AttributeError(f"'_SingleAccountView' object has no attribute '{name}'")


class GmailAccountManager:
    """Manages one or more Gmail accounts and aggregates detailed process summaries."""

    def __init__(self, settings: Optional[Any] = None, llm_client: Optional[Any] = None,
                 expenses_agent: Optional[Any] = None):
        self.settings = settings
        self.llm_client = llm_client
        self.expenses_agent = expenses_agent
        self._idle_running = False
        self._idle_thread = None

        self.clients: Dict[str, GmailIMAPClient] = {}
        for client in get_gmail_clients(force_reconnect=True):
            self.clients[client.email] = client
            client.set_message_callback(self._on_new_email_notification)

        if self.clients:
            logger.info(f"✅ GmailAccountManager initialized with {len(self.clients)} IMAP client(s)")
        else:
            logger.warning("⚠️ GmailAccountManager initialized without any IMAP clients")

    def _on_new_email_notification(self, notification: Dict):
        self.process_pending_emails()

    def _heal_corrupted_trackers(self):
        try:
            base_data_path = Path.home() / ".gmail_agent" / "cache"
            base_data_path.mkdir(parents=True, exist_ok=True)
            tracker_files = ["processed_emails.json", "history.json", "sender_cache.json", "tracker_email.json"]

            for file_name in tracker_files:
                target_file = base_data_path / file_name
                if not target_file.exists() or target_file.stat().st_size == 0:
                    fallback_structure = {"emails": {}} if file_name == "tracker_email.json" else {}
                    with open(target_file, "w", encoding="utf-8") as f:
                        json.dump(fallback_structure, f, indent=2)
        except Exception as e:
            logger.error(f"❌ Error during tracker validation loop: {e}")

    def _ensure_clients(self):
        if not self.clients:
            for client in get_gmail_clients(force_reconnect=True):
                self.clients[client.email] = client
                client.set_message_callback(self._on_new_email_notification)

    def process_pending_emails(self, max_emails: int = 50) -> Dict[str, Any]:
        """Runs the orchestrator graph for all accounts and returns flat aggregated stats for Telegram."""
        logger.info(f"📬 Processing up to {max_emails} pending emails across {len(self.clients)} account(s)...")
        
        self._heal_corrupted_trackers()
        self._ensure_clients()

        combined_summary = {
            "status": "success",
            "scanned": 0,
            "receipts_saved": 0,
            "expenses_total": 0.0,
            "processed_emails": [],  # High-detail tracking for Telegram
            "accounts": {}
        }

        if not self.clients:
            reset_gmail_clients()
            self._ensure_clients()
            if not self.clients:
                logger.error("❌ IMAP client connection failed during processing")
                combined_summary["status"] = "connection_failed"
                return combined_summary

        if not self.llm_client:
            logger.warning("⚠️ No LLM client provided to GmailAccountManager. Skipping graph run.")
            combined_summary["status"] = "missing_llm_client"
            return combined_summary

        any_success = False

        for email, client in self.clients.items():
            masked = mask_email(email)
            try:
                if not client.ensure_connected():
                    logger.error(f"❌ IMAP connection failed for {masked}")
                    combined_summary["accounts"][email] = {"status": "connection_failed"}
                    continue

                orchestrator = UnifiedGmailAPI(
                    settings=self.settings,
                    gmail_agent=_SingleAccountView(self, client),
                    expenses_agent=self.expenses_agent,
                    llm_client=self.llm_client,
                )

                result = orchestrator.run(max_results=max_emails)
                combined_summary["accounts"][email] = result
                any_success = True
                if isinstance(result, dict):
                    UnifiedTracker.record_results(email, result.get("processed_emails") or [])
                    try:
                        ReviewQueue.record_decisions(email, result.get("processed_emails") or [])
                    except Exception as exc:
                        logger.warning(f"Could not write decision log: {exc}")
                logger.debug(f"🏁 [{masked}] Orchestrator process complete: {result['status']}")
                

                # Accumulate values from each email account into flat top-level metrics
                if isinstance(result, dict):
                    combined_summary["scanned"] += result.get("scanned", 0)
                    combined_summary["receipts_saved"] += result.get("saved", result.get("receipts_saved", 0))
                    combined_summary["expenses_total"] += result.get("total", result.get("expenses_total", 0.0))
                    
                    # Accumulate structured message details lists
                    if "processed_emails" in result:
                        for item in result["processed_emails"]:
                            item["account"] = masked
                        combined_summary["processed_emails"].extend(result["processed_emails"])

            except Exception as e:
                logger.error(f"Error executing unified graph process for {masked}: {e}", exc_info=True)
                combined_summary["accounts"][email] = {"status": "error", "message": str(e)}

        # One global newest-first list across all accounts (stable sort: ties keep
        # per-account order).
        combined_summary["processed_emails"].sort(key=lambda e: e.get("received_ts", 0.0), reverse=True)

        combined_summary["status"] = "success" if any_success else "error"
        return combined_summary

    def process_all(self, max_emails: int = 50) -> Dict[str, Any]:
        """Alias for process_pending_emails."""
        return self.process_pending_emails(max_emails)

    def start_idle(self):
        import threading
        self._ensure_clients()
        if not self.clients:
            logger.error("❌ Cannot start IDLE: no IMAP clients configured.")
            return

        self._idle_running = True

        def _round_robin_idle_loop():
            while self._idle_running:
                if not self.clients:
                    time.sleep(5)
                    continue
                for email, client in list(self.clients.items()):
                    if not self._idle_running:
                        break
                    client.idle_once(window_seconds=10.0)
                time.sleep(1)

        self._idle_thread = threading.Thread(
            target=_round_robin_idle_loop, name="imap-idle-round-robin", daemon=True
        )
        self._idle_thread.start()

    def stop_idle(self):
        self._idle_running = False
        for client in self.clients.values():
            client.stop()