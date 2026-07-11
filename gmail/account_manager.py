# gmail/account_manager.py

import json
import logging
from pathlib import Path
from typing import Dict, Any, Optional, List
from .imap_client import get_imap_client, reset_imap_client
from .gmail_orchestrator import UnifiedGmailAPI

logger = logging.getLogger(__name__)


class GmailAccountManager:
    """Manages Gmail account - triggers the Unified Gmail pipeline for processing."""
    
    def __init__(self, settings: Optional[Dict] = None, llm_client: Optional[Any] = None,
                 expenses_agent: Optional[Any] = None):
        """Initialize Gmail account manager."""
        self.settings = settings
        self.llm_client = llm_client
        self.expenses_agent = expenses_agent
        
        # Initialize IMAP connection
        self.client = get_imap_client(force_reconnect=True)
        
        if self.client:
            self.client.set_message_callback(self._on_new_email_notification)
            logger.info("✅ GmailAccountManager initialized with IMAP client")
            
            try:
                count = self.client.fetch_unread_count()
                logger.info(f"📬 Found {count} unread emails at startup")
            except Exception as e:
                logger.warning(f"Could not get unread count: {e}")
        else:
            logger.warning("⚠️ GmailAccountManager initialized without IMAP client")
    
    def _on_new_email_notification(self, notification: Dict):
        """Handle new email notification - triggers orchestrator."""
        logger.info(f"📬 Received IMAP notification: {notification}")
        self.process_pending_emails()
        
    def _heal_corrupted_trackers(self):
        """Finds and repairs blank/corrupted tracking state files to clear JSON decode errors."""
        try:
            base_data_path = Path(getattr(self.settings, "data_dir", Path.home() / ".gmail_agent_data"))
            if not base_data_path.exists():
                base_data_path = Path("data")
                
            tracker_files = ["processed_emails.json", "history.json", "sender_cache.json"]
            for file_name in tracker_files:
                target_file = base_data_path / file_name
                if target_file.exists() and target_file.stat().st_size == 0:
                    logger.warning(f"🛠️ Found corrupted 0-byte state file: {target_file}. Repairing structural integrity...")
                    fallback_structure = {} if "cache" in file_name else []
                    with open(target_file, "w", encoding="utf-8") as f:
                        json.dump(fallback_structure, f)
        except Exception as e:
            logger.debug(f"Tracker healing check skipped: {e}")

    def process_pending_emails(self, max_emails: int = 50) -> Dict[str, Any]:
        """Runs the unified orchestrator graph to pull, classify, and save receipts."""
        logger.info(f"📬 Processing up to {max_emails} pending emails via Orchestrator...")
        
        try:
            # Clean up potential zero-byte tracking store crashes
            self._heal_corrupted_trackers()

            # Guarantee a clean session check
            if not self.client or not self.client.ensure_connected():
                reset_imap_client()
                self.client = get_imap_client(force_reconnect=True)
                if not self.client or not self.client.ensure_connected():
                    logger.error("❌ IMAP Client connection failed during processing")
                    return {"processed": 0, "status": "connection_failed"}

            if not self.llm_client:
                logger.warning("⚠️ No LLM client provided to GmailAccountManager. Skipping graph run.")
                return {"processed": 0, "status": "missing_llm_client"}

            # Instantiate the single unified agent handler
            orchestrator = UnifiedGmailAPI(
                settings=self.settings,
                gmail_agent=self,  # Passes self (wrapped as a GmailAPI inside the orchestrator)
                expenses_agent=self.expenses_agent,
                llm_client=self.llm_client
            )

            # ✅ Call the explicit pipeline entrypoint method mapped from gmail_orchestrator.py
            result = orchestrator.run(max_results=max_emails)
            
            logger.info(f"🏁 Orchestrator process complete: {result}")
            return result
            
        except Exception as e:
            logger.error(f"Error executing unified graph process: {e}", exc_info=True)
            return {"processed": 0, "status": "error", "message": str(e)}

    def process_all(self, max_emails: int = 50) -> Dict[str, Any]:
        """Alias for process_pending_emails."""
        return self.process_pending_emails(max_emails)
        
    def start_idle(self):
        """Start IDLE thread using underlying client."""
        if not self.client:
            self.client = get_imap_client(force_reconnect=True)
        if self.client:
            self.client.start_idle()
            
    def stop_idle(self):
        """Stop IDLE thread."""
        if self.client:
            self.client.stop()

    def fetch_all_unread(self) -> List[Dict]:
        """Direct access to client unread stream for the Graph Wrapper."""
        if not self.client:
            self.client = get_imap_client(force_reconnect=True)
            if not self.client:
                return []
        return self.client.fetch_all_unread()
    
    def mark_as_read(self, msg_id: int) -> bool:
        """Mark a message as read."""
        if not self.client:
            self.client = get_imap_client(force_reconnect=True)
            if not self.client:
                return False
        return self.client.mark_as_read(msg_id)
    
    def mark_as_unread(self, msg_id: int) -> bool:
        """Mark a message as unread."""
        if not self.client:
            self.client = get_imap_client(force_reconnect=True)
            if not self.client:
                return False
        return self.client.mark_as_unread(msg_id)

    def __len__(self):
        return 1
    
    def list_accounts(self) -> List[Dict]:
        """List configured accounts."""
        return [{
            "name": self.settings.gmail_email if self.settings else "default",
            "enabled": True,
            "token_file_exists": self.client is not None,
            "credentials_file_exists": bool(self.settings and self.settings.gmail_email),
            "needs_first_auth": False,
        }]
    
    def get_unread_counts(self) -> Dict[str, int]:
        """Get unread counts for accounts."""
        if not self.client:
            return {"default": 0}
        return {"default": self.client.fetch_unread_count()}