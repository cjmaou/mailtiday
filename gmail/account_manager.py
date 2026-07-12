# gmail/account_manager.py

import json
import logging
import time
from pathlib import Path
from typing import Dict, Any, Optional, List
from .imap_client import get_imap_clients, reset_imap_clients, GmailIMAPClient
from .gmail_orchestrator import UnifiedGmailAPI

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


class _SingleAccountView:
    """Thin per-account adapter updated to respect tracker_email.json."""

    def __init__(self, manager: "GmailAccountManager", client: GmailIMAPClient):
        self._manager = manager
        self._client = client
        self.tracker_path = Path.home() / ".gmail_agent" / "cache" / "tracker_email.json"

    @property
    def service(self):
        return self

    def is_email_processed(self, msg_id: str) -> bool:
        """Check if the email ID exists in tracker_email.json to avoid duplicates."""
        if not self.tracker_path.exists():
            return False
        try:
            with open(self.tracker_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return msg_id in data.get("emails", {})
        except Exception:
            return False

    def mark_as_tracked(self, msg_id: str, timestamp: str):
        """Save a processed email ID into tracker_email.json."""
        data = {"emails": {}}
        try:
            if self.tracker_path.exists():
                with open(self.tracker_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            
            if "emails" not in data:
                data["emails"] = {}
                
            data["emails"][msg_id] = timestamp
            
            self.tracker_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.tracker_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            logger.error(f"Failed to write to tracker_email.json: {e}")

    def fetch_all_unread(self):
        # Filter out emails that are already tracked in tracker_email.json
        raw_unread = self._client.fetch_all_unread()
        filtered_unread = [msg for msg in raw_unread if not self.is_email_processed(str(msg.get("id")))]
        return filtered_unread

    def mark_as_read(self, msg_id):
        # When an email is successfully handled, update our tracker file
        self.mark_as_tracked(str(msg_id), str(int(time.time())))
        return self._client.mark_as_read(msg_id)

    def mark_as_unread(self, msg_id):
        return self._client.mark_as_unread(msg_id)

    def __getattr__(self, name):
        return getattr(self._manager, name)

class GmailAccountManager:
    """Manages one or more Gmail accounts (comma-separated GMAIL_EMAIL/
    GMAIL_APP_PASSWORD in .env, capped by license tier - see imap_client.py)
    and triggers the Unified Gmail pipeline for each."""

    def __init__(self, settings: Optional[Dict] = None, llm_client: Optional[Any] = None,
                 expenses_agent: Optional[Any] = None):
        """Initialize Gmail account manager."""
        self.settings = settings
        self.llm_client = llm_client
        self.expenses_agent = expenses_agent
        self._idle_running = False
        self._idle_thread = None

        # One IMAP client per configured (license-permitted) account, keyed by real email.
        self.clients: Dict[str, GmailIMAPClient] = {}
        for client in get_imap_clients(force_reconnect=True):
            self.clients[client.email] = client
            client.set_message_callback(self._on_new_email_notification)

        if self.clients:
            logger.info(f"✅ GmailAccountManager initialized with {len(self.clients)} IMAP client(s)")
            for email, client in self.clients.items():
                try:
                    count = client.fetch_unread_count()
                    logger.info(f"📬 {mask_email(email)}: {count} unread emails at startup")
                except Exception as e:
                    logger.warning(f"Could not get unread count for {mask_email(email)}: {e}")
        else:
            logger.warning("⚠️ GmailAccountManager initialized without any IMAP clients")

    def _on_new_email_notification(self, notification: Dict):
        """Handle new email notification - triggers orchestrator."""
        logger.info(f"📬 Received IMAP notification: {notification}")
        self.process_pending_emails()

    def _heal_corrupted_trackers(self):
        """Finds, initializes, and repairs tracking state files to prevent execution failures."""
        try:
            # Explicitly target your true cache directory path inside WSL
            base_data_path = Path.home() / ".gmail_agent" / "cache"
            
            # Make sure the target directory exists first
            base_data_path.mkdir(parents=True, exist_ok=True)

            tracker_files = ["processed_emails.json", "history.json", "sender_cache.json", "tracker_email.json"]
            
            logger.info(f"🔎 Checking tracking state integrity inside directory: {base_data_path}")

            for file_name in tracker_files:
                target_file = base_data_path / file_name
                
                # Force initialize the file if it doesn't exist at all or is 0 bytes
                if not target_file.exists() or target_file.stat().st_size == 0:
                    if not target_file.exists():
                        logger.info(f"✨ Initializing missing tracking file: {file_name}")
                    else:
                        logger.warning(f"🛠️ Found corrupted 0-byte state file: {target_file}. Repairing structural integrity...")
                    
                    # tracker_email.json matches the dictionary schema layout {"emails": {}}
                    fallback_structure = {"emails": {}} if file_name == "tracker_email.json" else {}
                    with open(target_file, "w", encoding="utf-8") as f:
                        json.dump(fallback_structure, f, indent=2)
                else:
                    logger.info(f"📁 Tracker found: {file_name} ({target_file.stat().st_size} bytes) -> Status: Loaded successfully")

        except Exception as e:
            logger.error(f"❌ Error during tracker validation loop: {e}")

    def _ensure_clients(self):
        """(Re)build the client registry if it's empty, e.g. after a reset."""
        if not self.clients:
            for client in get_imap_clients(force_reconnect=True):
                self.clients[client.email] = client
                client.set_message_callback(self._on_new_email_notification)

    def process_pending_emails(self, max_emails: int = 50) -> Dict[str, Any]:
        """Runs the unified orchestrator graph for every configured account,
        pulling, classifying, and saving receipts. Returns a per-account
        breakdown plus an overall status."""
        logger.info(f"📬 Processing up to {max_emails} pending emails across {len(self.clients)} account(s)...")

        try:
            self._heal_corrupted_trackers()
            self._ensure_clients()

            if not self.clients:
                reset_imap_clients()
                self._ensure_clients()
                if not self.clients:
                    logger.error("❌ IMAP client connection failed during processing")
                    return {"status": "connection_failed", "accounts": {}}

            if not self.llm_client:
                logger.warning("⚠️ No LLM client provided to GmailAccountManager. Skipping graph run.")
                return {"status": "missing_llm_client", "accounts": {}}

            accounts_result: Dict[str, Any] = {}
            any_success = False

            for email, client in self.clients.items():
                masked = mask_email(email)
                try:
                    if not client.ensure_connected():
                        logger.error(f"❌ IMAP connection failed for {masked}")
                        accounts_result[email] = {"status": "connection_failed"}
                        continue

                    orchestrator = UnifiedGmailAPI(
                        settings=self.settings,
                        gmail_agent=_SingleAccountView(self, client),
                        expenses_agent=self.expenses_agent,
                        llm_client=self.llm_client,
                    )

                    result = orchestrator.run(max_results=max_emails)
                    accounts_result[email] = result
                    any_success = True
                    logger.info(f"🏁 [{masked}] Orchestrator process complete: {result}")

                except Exception as e:
                    logger.error(f"Error executing unified graph process for {masked}: {e}", exc_info=True)
                    accounts_result[email] = {"status": "error", "message": str(e)}

            return {
                "status": "success" if any_success else "error",
                "accounts": accounts_result,
            }

        except Exception as e:
            logger.error(f"Error executing unified graph process: {e}", exc_info=True)
            return {"status": "error", "message": str(e), "accounts": {}}

    def process_all(self, max_emails: int = 50) -> Dict[str, Any]:
        """Alias for process_pending_emails."""
        return self.process_pending_emails(max_emails)

    def start_idle(self):
        """Start a single background thread that round-robins a short IDLE
        window across all configured accounts, instead of one thread per
        account."""
        import threading
        self._ensure_clients()
        if not self.clients:
            logger.error("❌ Cannot start IDLE: no IMAP clients configured.")
            return

        self._idle_running = True

        def _round_robin_idle_loop():
            logger.info(
                f"📡 Starting round-robin IDLE loop across {len(self.clients)} "
                "account(s) on a single thread"
            )
            while self._idle_running:
                if not self.clients:
                    time.sleep(5)
                    continue
                for email, client in list(self.clients.items()):
                    if not self._idle_running:
                        break
                    client.idle_once(window_seconds=10.0)
                # brief yield between full passes so we don't busy-loop
                time.sleep(1)
            logger.info("📡 Round-robin IDLE loop stopped")

        self._idle_thread = threading.Thread(
            target=_round_robin_idle_loop, name="imap-idle-round-robin", daemon=True
        )
        self._idle_thread.start()
        logger.info("📡 Round-robin IDLE thread started")

    def stop_idle(self):
        """Stop the round-robin IDLE loop and disconnect all accounts."""
        self._idle_running = False
        for client in self.clients.values():
            client.stop()

    def fetch_all_unread(self, account: Optional[str] = None) -> List[Dict]:
        """Fetch unread messages. If `account` (email) is given, only that
        account's messages are returned; otherwise messages from every
        configured account are combined."""
        self._ensure_clients()
        if not self.clients:
            return []
        if account:
            client = self.clients.get(account)
            return client.fetch_all_unread() if client else []
        messages = []
        for client in self.clients.values():
            messages.extend(client.fetch_all_unread())
        return messages

    def mark_as_read(self, msg_id: int, account: Optional[str] = None) -> bool:
        """Mark a message as read on a specific account. If `account` isn't
        given, defaults to the first configured account (legacy single-account
        behavior) - pass `account` explicitly whenever more than one account
        is configured, since message IDs are only unique per-mailbox."""
        client = self._resolve_client(account)
        return client.mark_as_read(msg_id) if client else False

    def mark_as_unread(self, msg_id: int, account: Optional[str] = None) -> bool:
        """Mark a message as unread. See mark_as_read() for the `account` note."""
        client = self._resolve_client(account)
        return client.mark_as_unread(msg_id) if client else False

    def _resolve_client(self, account: Optional[str]) -> Optional[GmailIMAPClient]:
        self._ensure_clients()
        if not self.clients:
            return None
        if account:
            return self.clients.get(account)
        if len(self.clients) > 1:
            logger.warning(
                "⚠️ mark_as_read/unread called without an explicit account while "
                f"{len(self.clients)} accounts are configured - defaulting to the "
                "first configured account. Pass `account=<email>` to disambiguate."
            )
        return next(iter(self.clients.values()), None)

    def __len__(self):
        return len(self.clients) if self.clients else 1

    def list_accounts(self) -> List[Dict]:
        """List configured accounts (emails masked)."""
        self._ensure_clients()
        if not self.clients:
            return [{
                "name": mask_email(self.settings.gmail_email) if self.settings and getattr(self.settings, "gmail_email", None) else "default",
                "enabled": False,
                "token_file_exists": False,
                "credentials_file_exists": bool(self.settings and getattr(self.settings, "gmail_email", None)),
                "needs_first_auth": False,
            }]
        return [
            {
                "name": mask_email(email),
                "enabled": True,
                "token_file_exists": True,
                "credentials_file_exists": True,
                "needs_first_auth": False,
            }
            for email in self.clients
        ]

    def get_unread_counts(self) -> Dict[str, int]:
        """Get unread counts per account, keyed by masked email."""
        self._ensure_clients()
        if not self.clients:
            return {"default": 0}
        return {
            mask_email(email): client.fetch_unread_count()
            for email, client in self.clients.items()
        }