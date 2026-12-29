from __future__ import annotations
# gmail/account_manager.py

import json
import logging
import os
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, Any, Iterable, Optional, List, Set
from typing import TYPE_CHECKING
from .imap_client import get_imap_clients, reset_imap_clients
from .gmail_orchestrator import UnifiedGmailAPI
from .ports import mailbox_key
from .review_queue import ReviewQueue
from .settings import get_settings
from utils.license import License, LicenseError, get_license, limit_accounts
from utils.file_lock import profile_file_lock
from utils.runtime_paths import resolve_data_dir
from utils.trial_usage import remaining_trial_emails, reserve_trial_emails

if TYPE_CHECKING:                       # only for annotations; avoid runtime client imports here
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

_scan_registry_lock = threading.Lock()
_scan_mutexes: Dict[Path, threading.Lock] = {}


class _SingleAccountView:
    """Thin per-account adapter; persistent processing state is applied in the fetch node."""

    def __init__(self, manager: "GmailAccountManager", client: GmailIMAPClient,
                 trial_license: Optional[License] = None, trial_limit: int = 0,
                 *, license_provider: Optional[Callable[[], License]] = None,
                 account_id: Optional[str] = None):
        self._manager = manager
        self._client = client
        self._trial_license = trial_license
        self._trial_limit = trial_limit
        self._license_provider = license_provider
        self._account_id = account_id

    @property
    def email(self) -> str:
        return self._account_id or self._client.email

    def _current_license(self) -> Optional[License]:
        lic = self._license_provider() if self._license_provider is not None else self._trial_license
        if lic is not None and not lic.processing_allowed:
            raise LicenseError(lic.reason or "A valid signed Free, trial or Pro license is required.")
        if lic is not None and self._account_id is not None and self._account_id not in limit_accounts(
            list(self._manager.clients), lic,
        ):
            raise LicenseError("Capped Free processes only the first configured mailbox; other account data is preserved.")
        return lic

    @property
    def service(self):
        return self

    def mark_as_tracked(self, msg_id: str, timestamp: str):
        return None  # compatibility hook; gmail.fetch owns durable processing state

    def fetch_all_unread(self) -> List[Dict]:
        lic = self._current_license()
        messages = self._client.fetch_all_unread() or []
        if lic is not None and lic.daily_email_limit is not None:
            from .fetch import sort_newest_first
            messages = sort_newest_first([m for m in messages if m.get("id")])[:self._trial_limit]
        return messages

    def fetch_recent(self, since: float) -> List[Dict]:
        """Fetch read and unread mail from the recent window for explicit reprocessing."""
        lic = self._current_license()
        fetch_recent = getattr(self._client, "fetch_recent", None)
        if callable(fetch_recent):
            messages = fetch_recent(since) or []
        else:
            # Compatibility for injected clients; production IMAP adapters expose fetch_recent.
            messages = self._client.fetch_all_unread() or []
        if lic is not None and lic.daily_email_limit is not None:
            from .fetch import sort_newest_first
            messages = sort_newest_first([m for m in messages if m.get("id")])[:self._trial_limit]
        return messages

    def authorize_fetched_messages(self, messages: List[Dict]) -> List[Dict]:
        lic = self._current_license()
        if lic is None or lic.daily_email_limit is None:
            return messages
        reserved = reserve_trial_emails(lic, len(messages))
        return messages[:reserved]

    def mark_as_read(self, msg_id):
        self._current_license()
        return self._client.mark_as_read(msg_id)

    def mark_as_unread(self, msg_id):
        self._current_license()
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
        self.settings = settings if settings is not None else get_settings()
        self.llm_client = llm_client
        self.expenses_agent = expenses_agent
        self._poll_stop = threading.Event()
        self._poll_thread: Optional[threading.Thread] = None
        self._last_scan: Optional[Dict[str, Any]] = None

        self.clients: Dict[str, GmailIMAPClient] = {}
        for client in get_imap_clients(force_reconnect=True):
            key = mailbox_key(client)
            if key in self.clients:
                raise ValueError("Duplicate mailbox account identity.")
            self.clients[key] = client
            client.set_message_callback(self._on_new_email_notification)

        if self.clients:
            logger.debug(f"✅ GmailAccountManager initialized with {len(self.clients)} IMAP client(s)")
        else:
            logger.warning("⚠️ GmailAccountManager initialized without any IMAP clients")

    def _on_new_email_notification(self, notification: Dict):
        self.process_pending_emails()

    def _heal_corrupted_trackers(self):
        try:
            base_data_path = Path.home() / ".gmail_agent" / "cache"
            base_data_path.mkdir(parents=True, exist_ok=True)
            tracker_files = ["processed_emails.json", "history.json"]

            for file_name in tracker_files:
                target_file = base_data_path / file_name
                if not target_file.exists() or target_file.stat().st_size == 0:
                    fallback_structure = {}
                    with open(target_file, "w", encoding="utf-8") as f:
                        json.dump(fallback_structure, f, indent=2)
        except Exception as e:
            logger.error(f"❌ Error during tracker validation loop: {e}")

    def _ensure_clients(self):
        if not self.clients:
            for client in get_imap_clients(force_reconnect=True):
                key = mailbox_key(client)
                if key in self.clients:
                    raise ValueError("Duplicate mailbox account identity.")
                self.clients[key] = client
                client.set_message_callback(self._on_new_email_notification)

    def process_pending_emails(
        self, max_emails: Optional[int] = 50, *, reprocess_since: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Runs the orchestrator graph for all accounts and returns flat aggregated stats for Telegram."""
        lock_path = resolve_data_dir() / "mailbox-scan.lock"
        with _scan_registry_lock:
            mutex = _scan_mutexes.setdefault(lock_path, threading.Lock())
        if not mutex.acquire(blocking=False):
            return {"status": "skipped", "reason": "A mailbox scan is already running."}
        try:
            with profile_file_lock(lock_path):
                if reprocess_since is None:
                    result = self._process_pending_emails(max_emails)
                else:
                    result = self._process_pending_emails(max_emails, reprocess_since=reprocess_since)
            self._last_scan = {
                "completed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "status": result.get("status", "unknown"),
                "scanned": result.get("scanned", 0),
            }
            return result
        except Exception:
            self._last_scan = {
                "completed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "status": "error",
                "scanned": 0,
            }
            raise
        finally:
            mutex.release()

    def _process_pending_emails(
        self, max_emails: Optional[int], *, reprocess_since: Optional[float] = None,
    ) -> Dict[str, Any]:
        logger.debug(f"📬 Processing up to {max_emails} pending emails across {len(self.clients)} account(s)...")
        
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
            reset_imap_clients()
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
        lic = get_license()
        trial_remaining = None
        if not lic.processing_allowed:
            combined_summary["status"] = "trial_unavailable"
            combined_summary["message"] = lic.reason
            logger.warning("Gmail scan blocked (%s): %s",
                           combined_summary["status"], combined_summary["message"])
            return combined_summary
        if lic.daily_email_limit is not None:
            try:
                trial_remaining = remaining_trial_emails(lic)
            except LicenseError as exc:
                logger.warning("Trial unavailable: %s", exc)
                combined_summary["status"] = "trial_unavailable"
                combined_summary["message"] = str(exc)
                return combined_summary
            if trial_remaining <= 0:
                combined_summary["status"] = "trial_daily_limit_reached"
                combined_summary["message"] = (
                    f"{lic.display_name} limit reached: {lic.trial_daily_limit} emails per day."
                )
                logger.warning("Gmail scan blocked (%s): %s",
                               combined_summary["status"], combined_summary["message"])
                return combined_summary

        for email, client in self.clients.items():
            lic = get_license()
            if email not in limit_accounts(list(self.clients), lic):
                combined_summary["accounts"][email] = {
                    "status": "free_account_limit",
                    "message": "Capped Free retains the first configured mailbox; this account's data is preserved.",
                }
                continue
            if not lic.processing_allowed:
                combined_summary["status"] = "trial_unavailable"
                combined_summary["message"] = lic.reason
                logger.warning("Gmail scan blocked (%s): %s",
                               combined_summary["status"], combined_summary["message"])
                return combined_summary
            try:
                trial_remaining = (
                    remaining_trial_emails(lic) if lic.daily_email_limit is not None else None
                )
            except LicenseError as exc:
                logger.warning("Email quota unavailable: %s", exc)
                combined_summary.update(status="trial_unavailable", message=str(exc))
                return combined_summary
            if trial_remaining is not None:
                if trial_remaining <= 0:
                    combined_summary["status"] = "trial_daily_limit_reached"
                    combined_summary["message"] = (
                        f"{lic.display_name} limit reached: {lic.trial_daily_limit} emails per day."
                    )
                    logger.warning("Gmail scan quota reached (%s): %s; scanned: %d",
                                   combined_summary["status"], combined_summary["message"],
                                   combined_summary["scanned"])
                    break
                account_limit = trial_remaining if max_emails is None else min(max_emails, trial_remaining)
            else:
                account_limit = max_emails
            masked = mask_email(client.email)
            try:
                if not client.ensure_connected():
                    logger.error(f"❌ IMAP connection failed for {masked}")
                    combined_summary["accounts"][email] = {"status": "connection_failed"}
                    continue

                orchestrator = UnifiedGmailAPI(
                    settings=self.settings,
                    gmail_agent=_SingleAccountView(
                        self, client, lic, account_limit,
                        license_provider=get_license, account_id=email,
                    ),
                    expenses_agent=self.expenses_agent,
                    llm_client=self.llm_client,
                )

                if reprocess_since is None:
                    result = orchestrator.run(max_results=account_limit)
                else:
                    result = orchestrator.run(max_results=account_limit, reprocess_since=reprocess_since)
                combined_summary["accounts"][email] = result
                if not isinstance(result, dict) or result.get("status") not in {"success", "partial"}:
                    logger.error("Processing failed for %s: %s", masked, result)
                    continue
                any_success = True
                if isinstance(result, dict):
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

                lic = get_license()
                trial_remaining = (
                    remaining_trial_emails(lic) if lic.daily_email_limit is not None else None
                )
            except LicenseError as exc:
                logger.warning("Email processing entitlement or quota unavailable for %s: %s", masked, exc)
                combined_summary["accounts"][email] = {"status": "trial_unavailable", "message": str(exc)}
                combined_summary.update(status="trial_unavailable", message=str(exc))
                return combined_summary
            except Exception as e:
                logger.error(f"Error executing unified graph process for {masked}: {e}", exc_info=True)
                combined_summary["accounts"][email] = {"status": "error", "message": str(e)}

        # One global newest-first list across all accounts (stable sort: ties keep
        # per-account order).
        combined_summary["processed_emails"].sort(key=lambda e: e.get("received_ts", 0.0), reverse=True)

        if trial_remaining is not None and trial_remaining <= 0:
            combined_summary["status"] = "trial_daily_limit_reached"
            combined_summary["message"] = (
                f"{lic.display_name} limit reached: {lic.trial_daily_limit} emails per day."
            )
        else:
            combined_summary["status"] = "success" if any_success else "error"
        return combined_summary

    def process_all(self, max_emails: Optional[int] = 50, *, reprocess_since: Optional[float] = None) -> Dict[str, Any]:
        """Alias for process_pending_emails."""
        if reprocess_since is None:
            return self.process_pending_emails(max_emails)
        return self.process_pending_emails(max_emails, reprocess_since=reprocess_since)

    def get_scan_status(self) -> Dict[str, Any]:
        """Return the latest completed scan and polling state for on-demand reports."""
        return {
            "polling": bool(self._poll_thread and self._poll_thread.is_alive()),
            "last_scan": dict(self._last_scan) if self._last_scan else None,
        }

    def start_polling(self):
        """Scan all accounts at intervals after the caller's startup scan."""
        if self._poll_thread is not None and self._poll_thread.is_alive():
            return

        interval = self.settings.email_check_interval
        self._poll_stop.clear()

        def _poll_loop():
            while not self._poll_stop.wait(interval):
                try:
                    result = self.process_pending_emails()
                    if result.get("status") != "success":
                        logger.warning("Gmail polling scan returned status: %s", result.get("status"))
                except Exception:
                    logger.exception("Gmail polling scan failed; retrying after %s seconds", interval)
        self._poll_thread = threading.Thread(
            target=_poll_loop, name="gmail-polling", daemon=True
        )
        self._poll_thread.start()
        logger.debug("Gmail polling enabled: %s seconds between scans", interval)

    def stop_polling(self):
        self._poll_stop.set()
        if self._poll_thread is not None and self._poll_thread is not threading.current_thread():
            self._poll_thread.join()
        for client in self.clients.values():
            client.stop()

    def start_idle(self):
        """Compatibility entry point for callers using the former IDLE monitor."""
        self.start_polling()

    def stop_idle(self):
        """Compatibility entry point for stopping mailbox monitoring."""
        self.stop_polling()