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
    

    def set_message_callback(self, callback: Callable[[List[Any]], Any]):
        """Register the entry point notification hook callback handler."""
        self._on_message_callback = callback


    def connect(self) -> bool:
        """Connect to Gmail IMAP server with low-level socket timeouts and keep-alives."""
        logger.debug(f"🔌 Connecting to {self.imap_server} as {self.email}")
        try:
            # Enforce global timeout context window during synchronization handshakes
            socket.setdefaulttimeout(30.0)
            
            self.client = IMAPClient(self.imap_server, ssl=True)
            
            # Enable low-level keep-alives on connection socket descriptor maps
            sock = self.client._imap.sock
            if sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                if hasattr(socket, "IPPROTO_TCP"):
                    if hasattr(socket, "TCP_KEEPIDLE"):
                        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 60)
                    if hasattr(socket, "TCP_KEEPINTVL"):
                        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 10)
                    if hasattr(socket, "TCP_KEEPCNT"):
                        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3)

            self.client.login(self.email, self.app_password)
            self.client.select_folder("INBOX", readonly=True)
            logger.info(f"✅ Connected to Gmail IMAP: {self.email}")
            return True
        except Exception as e:
            logger.error(f"❌ Connection error: {e}")
            self.client = None
            return False

    def is_connected(self) -> bool:
        """Verify connection stability via low-overhead ping framework checks."""
        if not self.client:
            return False
        try:
            self.client.noop()
            return True
        except Exception:
            return False

    def fetch_unread(self) -> List[Dict[str, Any]]:
        """Pure read-only fetch using BODY.PEEK to keep message state intact."""
        if not self.is_connected() and not self.connect():
            logger.error("Refusing fetch: connection unavailable.")
            return []
            
        try:
            messages = []
            uids = self.client.search(["UNSEEN"])
            if not uids:
                return []
                
            logger.info(f"🔎 UNSEEN search returned {len(uids)} unread message IDs")
            raw_responses = self.client.fetch(uids, [_PEEK_FETCH_ITEM])
            
            for uid, data in raw_responses.items():
                if _PEEK_RESPONSE_KEY in data:
                    raw_bytes = data[_PEEK_RESPONSE_KEY]
                    msg = email.message_from_bytes(raw_bytes)
                    msg["id"] = str(uid)
                    messages.append(msg)
            
            logger.info(f"📥 Fetched {len(messages)} unread messages successfully")
            return messages
        except Exception as e:
            logger.error(f"Error fetching unread messages: {e}")
            return []

    def start_idle_listener(self, callback: Callable[[List[Any]], Any]):
        """Runs the continuous IMAP IDLE real-time event pipeline."""
        self._on_message_callback = callback
        self._running = True
        
        logger.info("📡 Starting IMAP IDLE listener (with sleep/wake protection)...")
        
        while self._running:
            try:
                # ✅ MINIMAL CHANGE: Proactively check and recover connection health on wake up
                if not self.is_connected():
                    logger.info("🔄 Re-establishing broken connection context...")
                    if not self.connect():
                        time.sleep(10)
                        continue

                # ✅ MINIMAL CHANGE: Pass a 2-minute (120s) timeout block to IDLE.
                # This breaks the block safely to confirm that the OS didn't freeze or drop the socket.
                self.client.idle()
                
                idle_start = time.time()
                while self._running:
                    # Refresh idle context window periodically to evaluate socket state changes
                    if time.time() - idle_start > 120:
                        break
                        
                    responses = self.client.idle_check(timeout=10.0)
                    if responses:
                        logger.debug(f"IDLE activity detected: {responses}")
                        has_new = any(resp[1] == b"EXISTS" for resp in responses if len(resp) > 1)
                        if has_new:
                            logger.info("🔔 New email signal identified inside idle loop.")
                            self._pending_notification = True
                            break

                self.client.idle_done()
                
                if self._pending_notification:
                    self._pending_notification = False
                    unread_messages = self.fetch_unread()
                    if unread_messages and self._on_message_callback:
                        self._on_message_callback(unread_messages)

            except (socket.timeout, socket.error, Exception) as err:
                logger.warning(f"⚠️ Network drop detected during sleep/wake transition: {err}")
                try:
                    self.client.idle_done()
                except:
                    pass
                self.disconnect()
                time.sleep(5)

    def disconnect(self):
        """Disconnect safely from the server."""
        if self.client:
            try:
                self.client.logout()
            except:
                pass
            self.client = None
            logger.debug("🔌 Cleanly disconnected IMAP client descriptor context.")

    def stop(self):
        """Signals listener termination loop parameters cleanly."""
        self._running = False
        try:
            if self.client:
                self.client.idle_done()
        except:
            pass
        self.disconnect()
    def ensure_connected(self) -> bool:
            """Alias wrapper to match AccountManager's interface."""
            return self.is_connected() or self.connect()

    def start_idle(self):
        """Alias wrapper to match AccountManager's interface."""
        if self._on_message_callback:
            self.start_idle_listener(self._on_message_callback)
        else:
            logger.error("❌ Cannot start IDLE: No message callback set.")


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