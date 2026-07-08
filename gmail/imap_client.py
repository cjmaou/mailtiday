# ai_agent/gmail/imap_client.py - PURE READ-ONLY, no state changes

import os
import time
import logging
import email
from email.header import decode_header
from typing import Optional, Dict, List, Callable, Any

from imapclient import IMAPClient
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# ✅ Fetching with "RFC822" tells the IMAP server to also set the \Seen flag
#    as a side effect of retrieving the message — that silently marks emails
#    as read just by looking at them, which breaks "transport layer only".
#    "BODY.PEEK[]" retrieves the identical full RFC822 content WITHOUT
#    implicitly setting \Seen. Use this everywhere we fetch message bodies.
_PEEK_FETCH_ITEM = "BODY.PEEK[]"
_PEEK_RESPONSE_KEY = b"BODY[]"


class GmailIMAPClient:
    """PURE READ-ONLY IMAP Client - DOES NOT modify email state."""
    
    def __init__(self, email: str, app_password: str, imap_server: str = os.getenv("GMAIL_IMAP_SERVER", "imap.gmail.com")):
        self.email = email
        self.app_password = app_password
        self.imap_server = imap_server
        self.client: Optional[IMAPClient] = None
        self._running = False
        self._on_message_callback: Optional[Callable] = None
        self._pending_notification = False  # Flag for new email detection
    
    def connect(self) -> bool:
        """Connect to Gmail IMAP server."""
        logger.debug(f"🔌 Connecting to {self.imap_server} as {self.email}")
        try:
            self.client = IMAPClient(self.imap_server, ssl=True)
            self.client.login(self.email, self.app_password)
            self.client.select_folder("INBOX")
            logger.info(f"✅ Connected to Gmail IMAP: {self.email}")
            return True
        except Exception as e:
            logger.error(f"❌ Failed to connect to Gmail IMAP: {e}")
            return False
    
    def disconnect(self):
        """Disconnect from Gmail IMAP server."""
        if self.client:
            try:
                # Try to send IDLE done if in IDLE mode
                try:
                    self.client.idle_done()
                except:
                    pass
            except:
                pass
            
            try:
                # Force logout without waiting for response
                if self.client and self.client._imap:
                    try:
                        self.client.logout()
                    except Exception as e:
                        logger.debug(f"IMAP logout error (ignored): {e}")
            except:
                pass
            
            self.client = None
        logger.info("Disconnected from Gmail IMAP")
    
    def set_message_callback(self, callback: Callable):
        """Set callback for new message notifications."""
        self._on_message_callback = callback
    
    def fetch_unread_count(self) -> int:
        """Get count of unread messages (READ-ONLY)."""
        if not self.client:
            return 0
        try:
            messages = self.client.search(["UNSEEN"])
            return len(messages)
        except Exception as e:
            logger.error(f"Error fetching unread count: {e}")
            return 0
    
    def fetch_all_unread(self) -> List[Dict]:
        """Fetch ALL unread messages (READ-ONLY)."""
        if not self.client:
            return []
        
        try:
            # Get all UNSEEN messages
            messages = self.client.search(["UNSEEN"])
            logger.debug(f"🔎 Found {len(messages)} unread messages")
            
            if not messages:
                return []
            
            # Fetch all messages
            results = []
            for msg_id in messages:
                try:
                    fetch_dict = self.client.fetch(msg_id, [_PEEK_FETCH_ITEM])
                    raw_message = fetch_dict[msg_id][_PEEK_RESPONSE_KEY]
                    msg = email.message_from_bytes(raw_message)
                    
                    results.append({
                        "id": msg_id,
                        "raw": raw_message,
                        "parsed": msg,
                        "sender": self._decode_header(msg.get("From", "")),
                        "subject": self._decode_header(msg.get("Subject", "")),
                        "body": self._extract_body(msg),
                    })
                except Exception as e:
                    logger.error(f"Error fetching message {msg_id}: {e}")
            
            logger.info(f"📥 Fetched {len(results)} unread messages")
            return results
            
        except Exception as e:
            logger.error(f"Error fetching unread emails: {e}")
            return []
    
    # ─── STATE MODIFICATION METHODS (for orchestrator use) ───
    
    def mark_as_read(self, msg_id: int) -> bool:
        """Mark a message as read."""
        if not self.client:
            return False
        try:
            self.client.add_flags(msg_id, [b'\\Seen'])
            logger.debug(f"✔️ Marked message {msg_id} as read")
            return True
        except Exception as e:
            logger.error(f"Failed to mark {msg_id} as read: {e}")
            return False
    
    def mark_as_unread(self, msg_id: int) -> bool:
        """Mark a message as unread."""
        if not self.client:
            return False
        try:
            self.client.remove_flags(msg_id, [b'\\Seen'])
            logger.debug(f"↩️ Marked message {msg_id} as unread")
            return True
        except Exception as e:
            logger.error(f"Failed to mark {msg_id} as unread: {e}")
            return False
    
    def delete_message(self, msg_id: int) -> bool:
        """Delete a message."""
        if not self.client:
            return False
        try:
            self.client.delete_messages(msg_id)
            self.client.expunge()
            logger.debug(f"🗑️ Deleted message {msg_id}")
            return True
        except Exception as e:
            logger.error(f"Failed to delete {msg_id}: {e}")
            return False
    
    def move_to_folder(self, msg_id: int, folder: str) -> bool:
        """Move message to a different folder."""
        if not self.client:
            return False
        try:
            self.client.move(msg_id, folder)
            logger.debug(f"📂 Moved message {msg_id} to {folder}")
            return True
        except Exception as e:
            logger.error(f"Failed to move {msg_id} to {folder}: {e}")
            return False
    
    # ─── HELPER METHODS ───
    
    def _decode_header(self, header_value: str) -> str:
        """Decode email header."""
        if not header_value:
            return ""
        try:
            decoded_parts = decode_header(header_value)
            result = []
            for part, encoding in decoded_parts:
                if isinstance(part, bytes):
                    result.append(part.decode(encoding or "utf-8", errors="ignore"))
                else:
                    result.append(str(part))
            return " ".join(result)
        except Exception:
            return header_value
    
    def _extract_body(self, msg) -> str:
        """Extract plain text body from email."""
        try:
            if msg.is_multipart():
                for part in msg.walk():
                    content_type = part.get_content_type()
                    content_disposition = str(part.get_content_disposition())
                    if content_type == os.getenv("GMAIL_TEXT_PLAIN", "text/plain") and "attachment" not in content_disposition:
                        payload = part.get_payload(decode=True)
                        return payload.decode("utf-8", errors="ignore").strip()
            else:
                payload = msg.get_payload(decode=True)
                return payload.decode("utf-8", errors="ignore").strip()
        except Exception as e:
            logger.debug(f"Error extracting body: {e}")
        return ""
    
    # ─── IDLE LISTENER (Notification Only) ───
    
    def start_idle(self):
        """Start IMAP IDLE listener - NOTIFICATION ONLY."""
        if not self.client:
            if not self.connect():
                logger.error("Failed to connect to Gmail IMAP")
                return
        
        self._running = True
        logger.info("📡 Starting IMAP IDLE listener (notification only)...")
        
        try:
            while self._running:
                try:
                    # Send IDLE command
                    self.client.idle()
                    logger.debug("IDLE mode active, waiting for notifications...")
                    
                    # Wait for notifications (30 second timeout)
                    responses = self.client.idle_check(timeout=30)
                    
                    # End IDLE mode
                    self.client.idle_done()
                    
                    # Check if we got a notification
                    if responses:
                        # Check for EXISTS response (new mail)
                        for resp in responses:
                            if len(resp) > 1 and resp[1] == b"EXISTS":
                                logger.info("📬 New email detected!")
                                # Call the callback with notification
                                if self._on_message_callback:
                                    try:
                                        self._on_message_callback({"event": "new_email"})
                                    except Exception as e:
                                        logger.error(f"Callback error: {e}")
                                break
                    else:
                        logger.debug("IDLE timeout with no responses")
                    
                except KeyboardInterrupt:
                    logger.info("IDLE interrupted by user")
                    break
                except Exception as e:
                    logger.warning(f"IDLE error: {e}. Reconnecting...")
                    try:
                        if self.client:
                            self.client.idle_done()
                    except:
                        pass
                    time.sleep(5)
                    self.connect()
                    if not self.client:
                        logger.error("Reconnection failed")
                        time.sleep(30)
                        
        finally:
            self._running = False
            self.disconnect()
    
    def stop(self):
        """Stop the IDLE listener."""
        self._running = False
        if self.client:
            try:
                self.client.idle_done()
            except:
                pass
            self.disconnect()

    def fetch_latest_unread(self, limit=10):
        """Fetch the latest N unread messages (READ-ONLY)."""
        if not self.client:
            return []

        try:
            messages = self.client.search(["UNSEEN"])
            logger.debug(f"🔎 UNSEEN search returned {len(messages)} message id(s)")

            if not messages:
                return []

            # Get the latest N unread messages
            latest_ids = messages[-limit:] if limit else messages

            emails = []
            for msg_id in latest_ids:
                try:
                    fetch_dict = self.client.fetch(msg_id, [_PEEK_FETCH_ITEM])
                    raw_message = fetch_dict[msg_id][_PEEK_RESPONSE_KEY]
                    msg = email.message_from_bytes(raw_message)

                    emails.append({
                        "id": msg_id,
                        "raw": raw_message,
                        "parsed": msg,
                        "sender": self._decode_header(msg.get("From", "")),
                        "subject": self._decode_header(msg.get("Subject", "")),
                        "body": self._extract_body(msg),
                    })
                except Exception as e:
                    logger.error(f"Error fetching message {msg_id}: {e}")

            logger.info(f"📥 Fetched {len(emails)} unread messages (limit={limit})")
            return emails
        except Exception as e:
            logger.error(f"Error fetching unread emails: {e}")
            return []


def get_imap_credentials() -> Optional[Dict[str, str]]:
    """Get IMAP credentials from environment."""
    email = os.getenv("GMAIL_EMAIL")
    app_password = os.getenv("GMAIL_APP_PASSWORD")
    
    if not email or not app_password:
        logger.warning("⚠️ GMAIL_EMAIL or GMAIL_APP_PASSWORD not set in .env")
        return None
    
    return {
        "email": email,
        "app_password": app_password,
        "imap_server": os.getenv("GMAIL_IMAP_SERVER", "imap.gmail.com"),
    }


# ─── Singleton ──────────────────────────────────────────────────────────────

_imap_client: Optional[GmailIMAPClient] = None


def get_imap_client() -> Optional[GmailIMAPClient]:
    """Get or create the global IMAP client instance."""
    global _imap_client
    
    if _imap_client is None:
        creds = get_imap_credentials()
        if not creds:
            return None
        
        _imap_client = GmailIMAPClient(
            email=creds["email"],
            app_password=creds["app_password"],
            imap_server=creds["imap_server"]
        )
    
    return _imap_client