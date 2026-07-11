# Check what methods exist in PatternCache
head -n 20 "$0"







cd ~/myrepo/gmail_agent
cat > gmail/account_manager.py << 'EOF'
# gmail/account_manager.py

import logging
from typing import Dict, Any, Optional, List
from .imap_client import get_imap_client, reset_imap_client

logger = logging.getLogger(__name__)


class GmailAccountManager:
    """Manages Gmail account - uses IMAP client in read-only mode."""
    
    def __init__(self, settings: Optional[Dict] = None, llm_client: Optional[Any] = None,
                 expenses_agent: Optional[Any] = None):
        """Initialize Gmail account manager."""
        self.settings = settings
        self.llm_client = llm_client
        self.expenses_agent = expenses_agent
        
        # Force fresh connection
        self.client = get_imap_client(force_reconnect=True)
        
        if self.client:
            # Set callback for new email notifications
            self.client.set_message_callback(self._on_new_email_notification)
            logger.info("✅ GmailAccountManager initialized with IMAP client")
            
            # Log unread count on startup
            try:
                count = self.client.fetch_unread_count()
                logger.info(f"📬 Found {count} unread emails at startup")
            except Exception as e:
                logger.warning(f"Could not get unread count: {e}")
        else:
            logger.warning("⚠️ GmailAccountManager initialized without IMAP client")
    
    def _on_new_email_notification(self, notification: Dict):
        """Handle new email notification - triggers orchestrator."""
        logger.info("📬 New email notification received")
        self.process_pending_emails()
    
    def process_pending_emails(self, limit: int = 10) -> Dict[str, Any]:
        """Process pending unread emails."""
        if not self.client:
            logger.error("IMAP client not connected")
            # Try to reconnect
            self.client = get_imap_client(force_reconnect=True)
            if not self.client:
                return {"error": "IMAP client not connected", "processed": 0}
        
        try:
            # Refresh connection to ensure we have latest data
            if not self.client.ensure_connected():
                logger.error("IMAP client connection lost and reconnect failed")
                # Reset and try again
                reset_imap_client()
                self.client = get_imap_client(force_reconnect=True)
                if not self.client:
                    return {"error": "IMAP client connection lost", "processed": 0}
            
            # Get count of unread emails
            unread_count = self.client.fetch_unread_count()
            logger.info(f"📬 Found {unread_count} unread emails")
            
            if unread_count == 0:
                return {"processed": 0, "status": "no_unread"}
            
            try:
                from .gmail_orchestrator import UnifiedGmailAPI
            except ImportError:
                try:
                    from gmail.gmail_orchestrator import UnifiedGmailAPI
                except ImportError:
                    from ai_agent.gmail.gmail_orchestrator import UnifiedGmailAPI
            
            expenses_agent = self.expenses_agent
            orchestrator = UnifiedGmailAPI(
                settings=self.settings,
                gmail_agent=self.client,
                expenses_agent=expenses_agent,
                llm_client=self.llm_client,
            )
            result = orchestrator.run(max_results=limit)
            
            return result
            
        except Exception as e:
            logger.error(f"Error processing pending emails: {e}")
            import traceback
            traceback.print_exc()
            # Reset client on error
            reset_imap_client()
            self.client = get_imap_client(force_reconnect=True)
            return {"error": str(e), "processed": 0}
    
    def process_all(self, limit: int = 50) -> Dict[str, Any]:
        """Process all pending emails (alias for process_pending_emails)."""
        logger.info(f"📬 Processing up to {limit} pending emails...")
        return self.process_pending_emails(limit=limit)
    
    def start_listener(self):
        """Start the IDLE listener."""
        if self.client:
            logger.info("📡 Starting Gmail IDLE listener...")
            self.client.start_idle()
        else:
            logger.error("Cannot start listener - IMAP client not connected")
            # Try to reconnect
            self.client = get_imap_client(force_reconnect=True)
            if self.client:
                self.client.start_idle()
    
    def start_idle(self):
        """Alias for start_listener() - maintains compatibility."""
        self.start_listener()
    
    def stop_idle(self):
        """Stop the IDLE listener."""
        if self.client:
            try:
                self.client.stop_idle()
            except Exception as e:
                logger.warning(f"⚠️ Error during stop: {e}")
        logger.info("🛑 IDLE listener stopped")

    def stop_listener(self):
        """Stop the underlying IMAP client."""
        if self.client:
            try:
                self.client.stop()
            except Exception as e:
                logger.warning(f"⚠️ Error stopping IMAP client: {e}")
    
    def fetch_unread_count(self) -> int:
        """Get count of unread messages."""
        if not self.client:
            self.client = get_imap_client(force_reconnect=True)
            if not self.client:
                return 0
        return self.client.fetch_unread_count()
    
    def fetch_all_unread(self) -> List[Dict]:
        """Fetch all unread messages."""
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
        """Return number of configured accounts (always 1 for now)."""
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
        """Get unread counts for all accounts."""
        if self.client:
            return {self.settings.gmail_email: self.client.fetch_unread_count()}
        return {}
EOF

echo "✅ Updated account_manager.py with better reconnection handling"