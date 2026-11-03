from __future__ import annotations
# gmail/account_manager.py

import json
import logging
import os
import time
from pathlib import Path
from typing import Dict, Any, Optional, List
from typing import TYPE_CHECKING
from .client_factory import get_gmail_clients, reset_gmail_clients   # in-process IMAP or MCP, see GMAIL_AGENT_TRANSPORT
from .gmail_orchestrator import UnifiedGmailAPI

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

    @staticmethod
    def skip_enabled() -> bool:
        """Whether already-tracked emails are bypassed when fetching.

        Default is OFF: every email that is still UNREAD in the inbox is processed,
        even if its ID is in tracker_email.json (the tracker is still updated, so
        the history is kept). This allows wrongly classified emails to be
        re-processed by marking them unread again. Set GMAIL_AGENT_SKIP_TRACKED=true
        to restore the old "never process the same email twice" behaviour."""
        return os.getenv("GMAIL_AGENT_SKIP_TRACKED", "false").strip().lower() in ("1", "true", "yes", "on")

    @classmethod
    def should_skip(cls, message_id: str) -> bool:
        """True only when skipping is enabled AND the email is already tracked."""
        return cls.skip_enabled() and cls.is_processed(message_id)

    @classmethod
    def is_processed(cls, message_id: str) -> bool:
        """Pure lookup: is this ID recorded in tracker_email.json? (Does not decide skipping.)"""
        path = cls.get_path()
        if not path.exists() or path.stat().st_size == 0:
            return False
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return str(message_id) in data.get("emails", {})
        except Exception:
            return False

    @classmethod
    def mark_processed_batch(cls, message_ids: list):
        path = cls.get_path()
        try:
            data = {"emails": {}}
            if path.exists() and path.stat().st_size > 0:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            
            if "emails" not in data:
                data["emails"] = {}

            timestamp = str(int(time.time()))
            for msg_id in message_ids:
                data["emails"][str(msg_id)] = timestamp

            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            logger.info(f"📋 Successfully committed {len(message_ids)} message IDs to unified tracker.")
        except Exception as e:
            logger.error(f"Failed to write to tracker file: {e}")


class _SingleAccountView:
    """Thin per-account adapter updated to respect tracker_email.json."""

    def __init__(self, manager: "GmailAccountManager", client: GmailIMAPClient):
        self._manager = manager
        self._client = client

    @property
    def service(self):
        return self

    def is_email_processed(self, msg_id: str) -> bool:
        return UnifiedTracker.is_processed(str(msg_id))

    def mark_as_tracked(self, msg_id: str, timestamp: str):
        UnifiedTracker.mark_processed_batch([str(msg_id)])

    def fetch_all_unread(self) -> List[Dict]:
        raw_unread = self._client.fetch_all_unread()
        # Tracker-based skipping is optional (see UnifiedTracker.skip_enabled).
        return [msg for msg in raw_unread if not UnifiedTracker.should_skip(str(msg.get("id")))]

    def mark_as_read(self, msg_id):
        UnifiedTracker.mark_processed_batch([str(msg_id)])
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