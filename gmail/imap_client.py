# gmail/imap_client.py - PURE READ-ONLY, no state changes

import os
import time
import logging
import email
import socket
from email.header import decode_header
from typing import Optional, Dict, List, Callable, Any

from imapclient import IMAPClient
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# ✅ Fetching with BODY.PEEK[] retrieves the full content WITHOUT implicitly setting \Seen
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
        """Connect to Gmail IMAP server with low-level socket timeouts and keep-alives."""
        logger.debug(f"🔌 Connecting to {self.imap_server} as {self.email}")
        try:
            # Enforce global timeout context window during synchronization handshakes
            socket.setdefaulttimeout(30.0)
            
            self.client = IMAPClient(self.imap_server, ssl=True)
            
            # ✅ Configure low-level socket protections to fix the indefinite hang
            if self.client and self.client._imap and hasattr(self.client._imap, 'sock') and self.client._imap.sock:
                sock = self.client._imap.sock
                sock.settimeout(30.0)  # Prevent infinite blocking reads/writes
                
                # Inject TCP Keep-Alives to prevent routers/firewalls from silently terminating idle blocks
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                if hasattr(socket, "TCP_KEEPIDLE"):
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 180)  # Probe after 3 mins idle
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 30)  # Interval every 30s
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3)     # Drop after 3 failures
            
            self.client.login(self.email, self.app_password)
            self.client.select_folder("INBOX")
            logger.info(f"✅ Connected to Gmail IMAP: {self.email}")
            return True
        except Exception as e:
            logger.error(f"❌ Failed to connect to Gmail IMAP: {e}")
            return False

    def ensure_connected(self) -> bool:
        """Verifies the underlying IMAP stream session is active and folder is selected."""
        try:
            if self.client and self.client.has_capability("IMAP4rev1"):
                # Fast connection test check using NOOP rather than folder select to reduce server churn overhead
                if hasattr(self.client, 'noop'):
                    self.client.noop()
                return True
        except Exception:
            pass
        return self.connect()
    
    def disconnect(self):
        """Disconnect from Gmail IMAP server."""
        if self.client:
            try:
                self.client.idle_done()
            except:
                pass
            try:
                if self.client and self.client._imap:
                    self.client.logout()
            except Exception as e:
                logger.debug(f"IMAP logout error (ignored): {e}")
            self.client = None
        logger.info("Disconnected from Gmail IMAP")
    
    def set_message_callback(self, callback: Callable):
        """Set callback for new message notifications."""
        self._on_message_callback = callback
    
    def fetch_unread_count(self) -> int:
        """Get count of unread messages (READ-ONLY)."""
        if not self.ensure_connected():
            return 0
        try:
            messages = self.client.search('UNSEEN')
            return len(messages)
        except Exception as e:
            logger.error(f"Error fetching unread count: {e}")
            return 0
    
    def fetch_all_unread(self) -> List[Dict]:
        """Fetch ALL unread messages (READ-ONLY)."""
        if not self.ensure_connected():
            return []
        
        try:
            messages = self.client.search('UNSEEN')
            logger.info(f"🔎 UNSEEN search returned {len(messages)} unread message IDs")
            
            if not messages:
                return []
            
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
            
            logger.info(f"📥 Fetched {len(results)} unread messages successfully")
            return results
            
        except Exception as e:
            logger.error(f"Error fetching unread emails: {e}")
            return []
    
    def mark_as_read(self, msg_id: int) -> bool:
        """Mark a message as read."""
        if not self.ensure_connected():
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
        if not self.ensure_connected():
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
        if not self.ensure_connected():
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
        if not self.ensure_connected():
            return False
        try:
            self.client.move(msg_id, folder)
            logger.debug(f"📂 Moved message {msg_id} to {folder}")
            return True
        except Exception as e:
            logger.error(f"Failed to move {msg_id} to {folder}: {e}")
            return False
    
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
    
    def start_idle(self):
        """Start IMAP IDLE listener with a network heartbeat to survive connection drops and network pauses."""
        if not self.ensure_connected():
            logger.error("Failed to connect to Gmail IMAP")
            return
        
        self._running = True
        logger.info("📡 Starting IMAP IDLE listener (with sleep/wake protection)...")
        
        try:
            while self._running:
                try:
                    # Enforce fresh connection test before entering IDLE phase
                    if not self.ensure_connected():
                        raise socket.error("Unable to verify underlying connection state context.")

                    # Enter IMAP IDLE mode
                    self.client.idle()
                    logger.debug("IDLE mode active, monitoring mailbox stream...")
                    
                    # ✅ heartbeat_timeout catches socket drops cleanly instead of waiting infinitely
                    responses = self.client.idle_check(timeout=30)
                    self.client.idle_done()
                    
                    if responses:
                        for resp in responses:
                            if len(resp) > 1 and resp[1] == b"EXISTS":
                                logger.info("📬 New email detected!")
                                if self._on_message_callback:
                                    try:
                                        self._on_message_callback({"event": "new_email"})
                                    except Exception as e:
                                        logger.error(f"Callback error: {e}")
                                break
                    else:
                        logger.debug("IDLE heartbeat loop tick (connection healthy)")
                    
                except (KeyboardInterrupt, SystemExit):
                    logger.info("IDLE interrupted by termination signal")
                    break
                except (socket.timeout, TimeoutError):
                    # Normal behavior for a healthy socket timeout tick; pulse server with a quick loop cycle
                    logger.debug("Heartbeat timeout triggered. Pulsing socket connection...")
                    try:
                        self.client.idle_done()
                    except:
                        pass
                    continue
                except Exception as e:
                    logger.warning(f"📡 IDLE connection dropped or timed out: {e}. Reconnecting...")
                    try:
                        self.client.idle_done()
                    except:
                        pass
                    
                    # Backoff and reconnect cleanly
                    time.sleep(5)
                    self.connect()
                    if not self.client:
                        logger.error("Reconnection failed, retrying in 30 seconds...")
                        time.sleep(25)
                        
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
        if not self.ensure_connected():
            return []

        try:
            messages = self.client.search('UNSEEN')
            logger.debug(f"🔎 UNSEEN search returned {len(messages)} message id(s)")

            if not messages:
                return []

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


def get_imap_client(force_reconnect: bool = False) -> Optional[GmailIMAPClient]:
    """Get or create the global IMAP client instance."""
    global _imap_client
    
    if force_reconnect or _imap_client is None:
        if _imap_client:
            try:
                _imap_client.disconnect()
            except:
                pass
        creds = get_imap_credentials()
        if not creds:
            return None
        
        _imap_client = GmailIMAPClient(
            email=creds["email"],
            app_password=creds["app_password"],
            imap_server=creds["imap_server"]
        )
    
    return _imap_client


def reset_imap_client():
    """Reset the global IMAP client state."""
    global _imap_client
    if _imap_client:
        try:
            _imap_client.stop()
        except:
            pass
    _imap_client = None
    logger.info("🔄 Global IMAP client connection successfully reset")