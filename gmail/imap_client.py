from __future__ import annotations
# gmail/imap_client.py - explicit-mutation-only IMAP client (fetch_unread is
# read-only via BODY.PEEK; mark_as_read/unread are deliberate, explicit state
# changes performed only when the caller asks for them)

import os
import time
import logging
import email
import socket
import threading
from email.header import decode_header
from typing import Optional, Dict, List, Callable, Any

from imapclient import IMAPClient
from utils.env_loader import load_project_env  # noqa: F401

logger = logging.getLogger(__name__)

try:
    from utils.secrets_vault import get_secret
except ImportError:
    # Vault module unavailable for some reason - fall back to plain env vars
    # rather than crash the whole client (with a loud warning so it's obvious
    # this fallback is happening).
    def get_secret(name: str, default: Optional[str] = None) -> Optional[str]:
        logger.warning(f"⚠️ utils.secrets_vault unavailable - reading {name} from config.env/environment instead of the OS vault")
        return os.getenv(name, default)

try:
    from utils.privacy import mask_email
except ImportError:
    def mask_email(addr: str) -> str:
        """Fallback masker if utils.privacy isn't importable from this module's context."""
        if not addr or "@" not in addr:
            return "***"
        local, domain = addr.split("@", 1)
        if len(local) <= 2:
            masked_local = local[0] + "*" * max(len(local) - 1, 1)
        else:
            masked_local = local[0] + "*" * (len(local) - 2) + local[-1]
        return f"{masked_local}@{domain}"

# ✅ Fetching with BODY.PEEK[] retrieves the full content WITHOUT implicitly setting \Seen
_PEEK_FETCH_ITEM = "BODY.PEEK[]"
_PEEK_RESPONSE_KEY = b"BODY[]"

# ─── License-based account limits ──────────────────────────────────────────
# How many simultaneous Gmail accounts (comma-separated in GMAIL_EMAIL) each
# license tier is allowed to configure. Override the active tier with the
# LICENSE_TIER env var; unrecognized/unset values fall back to DEFAULT_LICENSE_TIER.
LICENSE_TIER_MAX_ACCOUNTS = {
    "free": 1,
    "standard": 3,   # current license type
    "pro": 3,
    "enterprise": 10,
}
DEFAULT_LICENSE_TIER = "standard"

# Hard backstop for the "silent dead socket" sleep/wake failure mode: if a
# client hasn't completed a successful IDLE cycle in this long, force a full
# disconnect+reconnect even though nothing has raised an exception.
MAX_STALE_SECONDS = 180


def _get_license_max_accounts() -> int:
    tier = os.getenv("LICENSE_TIER", DEFAULT_LICENSE_TIER).strip().lower()
    max_accounts = LICENSE_TIER_MAX_ACCOUNTS.get(tier)
    if max_accounts is None:
        logger.warning(
            f"⚠️ Unknown LICENSE_TIER={tier!r}; falling back to {DEFAULT_LICENSE_TIER!r} "
            f"tier limit ({LICENSE_TIER_MAX_ACCOUNTS[DEFAULT_LICENSE_TIER]} accounts)"
        )
        max_accounts = LICENSE_TIER_MAX_ACCOUNTS[DEFAULT_LICENSE_TIER]
    return max_accounts


class GmailIMAPClient:
    """IMAP client for a single Gmail account. fetch_unread() is pure
    read-only (BODY.PEEK never implicitly sets \\Seen); mark_as_read()/
    mark_as_unread() are separate, explicit, intentional state changes."""
    
    def __init__(self, email: str, app_password: str, imap_server: str = os.getenv("GMAIL_IMAP_SERVER", "imap.gmail.com")):
        self.email = email
        self.app_password = app_password
        self.imap_server = imap_server
        self.client: Optional[IMAPClient] = None
        self._running = False
        self._on_message_callback: Optional[Callable] = None
        self._pending_notification = False  # Flag for new email detection
        # IMAPClient/its socket is NOT thread-safe. The round-robin IDLE loop
        # (idle_once) and any on-demand call (e.g. a Telegram command
        # triggering process_pending_emails) both use this same connection.
        # Without serializing them, an on-demand command can get sent to the
        # server while the connection is mid-IDLE (a special server-side mode
        # where the ONLY valid input is DONE), corrupting the exchange and
        # hanging forever with no exception ever raised. This lock guarantees
        # only one logical IMAP operation touches the socket at a time.
        self._lock = threading.RLock()
        # 🐛 FIX: every failure path in this class (is_connected()'s noop(),
        # the except blocks below) only detects a dead connection if a call
        # actually *raises*. After a laptop sleep/wake cycle the socket can
        # go silently dead with nothing to catch: noop() can appear to
        # succeed, or idle_check() just keeps returning "no data yet" (which
        # is indistinguishable from a genuinely idle mailbox), so no
        # exception is ever thrown, connect()/disconnect() never run, and
        # the listener sits there forever "successfully" doing nothing.
        # This timestamp gives a wall-clock backstop: if too long has
        # passed since the last confirmed-good cycle, force a hard
        # reconnect regardless of whether anything actually raised.
        self._last_success_time = time.time()
    

    def set_message_callback(self, callback: Callable[[List[Any]], Any]):
        """Register the entry point notification hook callback handler."""
        self._on_message_callback = callback


    def connect(self) -> bool:
        """Connect to Gmail IMAP server with low-level socket timeouts and keep-alives."""
        with self._lock:
            logger.debug(f"🔌 Connecting to {self.imap_server} as {mask_email(self.email)}")
            # 🐛 FIX: the old client/socket was never closed before being
            # replaced. Across repeated sleep/wake reconnects this leaked a
            # dead file descriptor every time; also, an old connection stuck
            # mid-IDLE was simply abandoned instead of being told DONE/
            # logged out. Always tear down whatever's currently held first.
            if self.client is not None:
                try:
                    self.client.idle_done()
                except Exception:
                    pass
                try:
                    self.client.logout()
                except Exception:
                    pass
                self.client = None
            try:
                # Enforce global timeout context window during synchronization handshakes
                socket.setdefaulttimeout(30.0)
                
                self.client = IMAPClient(self.imap_server, ssl=True)
                
                # Enable low-level keep-alives on connection socket descriptor maps
                sock = self.client._imap.sock
                if sock:
                    # ✅ Critical for sleep/wake recovery: socket.setdefaulttimeout()
                    # above only affects sockets created afterward, and isn't reliably
                    # honored by every blocking read this library does internally
                    # (e.g. waiting for the "+ idling" ack in idle(), or the tagged
                    # response in idle_done()). After a real OS sleep/wake cycle the
                    # TCP connection can end up half-alive - locally it looks fine,
                    # but no bytes will ever arrive again - and without an explicit
                    # socket-level timeout that blocking read hangs forever with no
                    # exception raised, so the existing reconnect-on-error logic
                    # never gets a chance to fire. Setting the timeout directly on
                    # this socket object guarantees every send/recv on it is bounded.
                    sock.settimeout(30.0)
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
                self._last_success_time = time.time()
                logger.info(f"✅ Connected to Gmail IMAP: {mask_email(self.email)}")
                return True
            except Exception as e:
                logger.error(f"❌ Connection error for {mask_email(self.email)}: {e}")
                self.client = None
                return False

    def is_connected(self) -> bool:
        """Verify connection stability via low-overhead ping framework checks."""
        with self._lock:
            if not self.client:
                return False
            try:
                self.client.noop()
                return True
            except Exception:
                return False


    def list_all_message_ids(self) -> List[str]:
        """Return all INBOX message UIDs newest-first without changing message flags."""
        with self._lock:
            if not self.is_connected() and not self.connect():
                return []
            try:
                uids = self.client.search(["ALL"])
                return [str(uid) for uid in sorted(uids, key=lambda value: int(value), reverse=True)]
            except Exception as e:
                logger.error(f"Error listing messages for {mask_email(self.email)}: {e}")
                return []

    def list_all_message_ids_with_dates(self) -> List[tuple]:
        """Return (UID, timestamp) pairs for all INBOX messages, newest-first."""
        with self._lock:
            if not self.is_connected() and not self.connect():
                return []
            try:
                uids = self.client.search(["ALL"])
                if not uids:
                    return []
                fetched = self.client.fetch(uids, ["INTERNALDATE"])
                dated = []
                for uid in uids:
                    value = fetched.get(uid, {}).get(b"INTERNALDATE")
                    if value is None:
                        value = fetched.get(uid, {}).get("INTERNALDATE")
                    try:
                        timestamp = value.timestamp() if value is not None else float(uid)
                    except (AttributeError, TypeError, ValueError, OverflowError):
                        timestamp = float(uid)
                    dated.append((str(uid), timestamp))
                dated.sort(key=lambda pair: pair[1], reverse=True)
                return dated
            except Exception as e:
                logger.error(f"Error listing dated messages for {mask_email(self.email)}: {e}")
                return [(uid, float(uid)) for uid in self.list_all_message_ids()]

    def fetch_message_for_browse(self, msg_id: Any) -> Optional[Dict[str, Any]]:
        """Fetch one message's display metadata and short body preview using BODY.PEEK."""
        with self._lock:
            if not self.is_connected() and not self.connect():
                return None
            try:
                response = self.client.fetch([int(msg_id)], [_PEEK_FETCH_ITEM])
                entry = response.get(int(msg_id), {})
                raw_bytes = entry.get(_PEEK_RESPONSE_KEY)
                if not raw_bytes:
                    # Some IMAPClient versions return a string key for extensions.
                    raw_bytes = entry.get("BODY[]") or entry.get(b"RFC822")
                if not raw_bytes:
                    return None
                msg = email.message_from_bytes(raw_bytes)

                def _decode_header_value(value):
                    if not value:
                        return ""
                    pieces = []
                    for part, encoding in decode_header(value):
                        if isinstance(part, bytes):
                            try:
                                pieces.append(part.decode(encoding or "utf-8", errors="replace"))
                            except LookupError:
                                pieces.append(part.decode("utf-8", errors="replace"))
                        else:
                            pieces.append(part)
                    return "".join(pieces).strip()

                body_text = ""
                try:
                    if msg.is_multipart():
                        for part in msg.walk():
                            if part.get_content_type() == "text/plain" and not part.get("Content-Disposition", "").lower().startswith("attachment"):
                                payload = part.get_payload(decode=True)
                                if payload:
                                    charset = part.get_content_charset() or "utf-8"
                                    body_text = payload.decode(charset, errors="replace")
                                    break
                    else:
                        payload = msg.get_payload(decode=True)
                        if payload:
                            body_text = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
                except Exception:
                    body_text = ""

                # Collapse whitespace and limit the preview stored for learning.
                body_text = " ".join((body_text or "").split())[:2000]
                return {
                    "id": str(msg_id),
                    "sender": _decode_header_value(msg.get("From", "")),
                    "subject": _decode_header_value(msg.get("Subject", "")) or "(No subject)",
                    "date": msg.get("Date", ""),
                    "body": body_text,
                }
            except Exception as e:
                logger.error(f"Error fetching browse message {msg_id} for {mask_email(self.email)}: {e}")
                return None

    def fetch_unread(self) -> List[Dict[str, Any]]:
        """Pure read-only fetch using BODY.PEEK to keep message state intact."""
        with self._lock:
            if not self.is_connected() and not self.connect():
                logger.error(f"Refusing fetch: connection unavailable for {mask_email(self.email)}.")
                return []
                
            try:
                messages = []
                uids = self.client.search(["UNSEEN"])
                if not uids:
                    return []
                    
                logger.info(f"🔎 [{mask_email(self.email)}] UNSEEN search returned {len(uids)} unread message IDs")
                raw_responses = self.client.fetch(uids, [_PEEK_FETCH_ITEM])
                
                for uid, data in raw_responses.items():
                    if _PEEK_RESPONSE_KEY in data:
                        raw_bytes = data[_PEEK_RESPONSE_KEY]
                        msg = email.message_from_bytes(raw_bytes)
                        msg["id"] = str(uid)
                        messages.append(msg)
                
                logger.info(f"📥 [{mask_email(self.email)}] Fetched {len(messages)} unread messages successfully")
                return messages
            except Exception as e:
                logger.error(f"Error fetching unread messages for {mask_email(self.email)}: {e}")
                return []

    def fetch_unread_count(self) -> int:
        """Return the number of unread (UNSEEN) messages without fetching bodies."""
        with self._lock:
            if not self.is_connected() and not self.connect():
                logger.error(f"Refusing count: connection unavailable for {mask_email(self.email)}.")
                return 0
            try:
                uids = self.client.search(["UNSEEN"])
                return len(uids)
            except Exception as e:
                logger.error(f"Error counting unread messages for {mask_email(self.email)}: {e}")
                return 0

    def fetch_all_unread(self) -> List[Dict[str, Any]]:
        """Alias of fetch_unread() for callers expecting this method name."""
        return self.fetch_unread()

    def _set_seen_flag(self, msg_id: Any, add: bool) -> bool:
        """Explicitly add or remove the \\Seen flag on a message.

        This is a deliberate, explicit state change - distinct from
        fetch_unread(), which deliberately avoids ever setting \\Seen as a
        side effect of merely reading a message. The folder is briefly
        reselected read-write to perform the STORE command, then restored to
        read-only afterward (in a finally block, so it's restored even if the
        flag change itself fails) to preserve this client's normal
        read-only-by-default posture.
        """
        with self._lock:
            if not self.is_connected() and not self.connect():
                logger.error(f"Refusing flag change: connection unavailable for {mask_email(self.email)}.")
                return False
            try:
                uid = int(msg_id)
            except (TypeError, ValueError):
                logger.error(f"Invalid message id for flag change: {msg_id!r}")
                return False
            try:
                self.client.select_folder("INBOX", readonly=False)
                try:
                    if add:
                        self.client.add_flags([uid], [b"\\Seen"])
                    else:
                        self.client.remove_flags([uid], [b"\\Seen"])
                finally:
                    # Always restore read-only mode, even if the flag change above failed.
                    self.client.select_folder("INBOX", readonly=True)
                logger.info(f"✅ [{mask_email(self.email)}] Marked message {msg_id} as {'read' if add else 'unread'}")
                return True
            except Exception as e:
                logger.error(f"Error setting \\Seen={add} on message {msg_id} for {mask_email(self.email)}: {e}")
                return False

    def mark_as_read(self, msg_id: Any) -> bool:
        """Explicitly mark a message as read. This IS a deliberate state change."""
        return self._set_seen_flag(msg_id, add=True)

    def mark_as_unread(self, msg_id: Any) -> bool:
        """Explicitly mark a message as unread. This IS a deliberate state change."""
        return self._set_seen_flag(msg_id, add=False)

    def idle_once(self, window_seconds: float = 10.0) -> bool:
        """Run a single bounded IDLE window (reconnecting first if needed) and,
        if new mail is signaled, fetch it and invoke the message callback
        immediately. Returns True if new mail was processed, False otherwise.

        Unlike start_idle_listener() (which blocks forever running its own
        loop for one account), this method returns after `window_seconds` and
        is meant to be called repeatedly, round-robin, across several accounts
        from a single shared thread.

        Held under self._lock for its entire duration (including the blocking
        IDLE window) - this is deliberate: while a connection is mid-IDLE, the
        only valid input to it is DONE, so any on-demand command (e.g. a
        Telegram-triggered fetch/mark-as-read) MUST wait for the IDLE window
        to finish rather than being sent concurrently, or the two command
        streams interleave on the wire and one side hangs forever.
        """
        with self._lock:
            try:
                # 🐛 FIX: don't rely solely on is_connected()/exceptions to
                # notice a dead connection - after a sleep/wake cycle the
                # socket can go silently dead with noop() still "succeeding"
                # and idle_check() just returning empty forever, so nothing
                # ever raises. If it's been too long since the last
                # confirmed-good cycle, force a full reconnect regardless.
                stale = (time.time() - self._last_success_time) > MAX_STALE_SECONDS
                if stale and self.client is not None:
                    logger.warning(
                        f"⏱️ [{mask_email(self.email)}] No confirmed-good IDLE cycle in "
                        f"{MAX_STALE_SECONDS}s - forcing reconnect (likely a sleep/wake stale socket)."
                    )
                    self.disconnect()

                just_reconnected = False
                if not self.is_connected():
                    logger.info(f"🔄 [{mask_email(self.email)}] Re-establishing broken connection context...")
                    if not self.connect():
                        return False
                    just_reconnected = True

                # 🐛 FIX: IDLE only reports mail that arrives *while a session
                # is actively idling* - it tells us nothing about messages
                # that already exist on the server when a fresh IDLE starts.
                # If the connection was dead for hours (laptop asleep), any
                # mail that arrived during that outage is otherwise invisible
                # forever, until the next scheduled full scan or a manual
                # restart. So immediately after any reconnect, do one explicit
                # catch-up check for pending unread mail before resuming IDLE.
                if just_reconnected:
                    logger.info(f"📬 [{mask_email(self.email)}] Running post-reconnect catch-up scan for mail missed while offline...")
                    catchup_messages = self.fetch_unread()
                    if catchup_messages:
                        logger.info(f"📥 [{mask_email(self.email)}] Catch-up scan found {len(catchup_messages)} unread message(s).")
                        if self._on_message_callback:
                            self._on_message_callback(catchup_messages)

                self.client.idle()
                idle_start = time.time()
                got_new_mail = False
                while time.time() - idle_start < window_seconds:
                    remaining = window_seconds - (time.time() - idle_start)
                    responses = self.client.idle_check(timeout=min(5.0, max(remaining, 0.1)))
                    if responses:
                        logger.debug(f"[{mask_email(self.email)}] IDLE activity detected: {responses}")
                        has_new = any(resp[1] == b"EXISTS" for resp in responses if len(resp) > 1)
                        if has_new:
                            logger.info(f"🔔 [{mask_email(self.email)}] New email signal identified inside idle window.")
                            got_new_mail = True
                            break
                self.client.idle_done()
                # A full IDLE window completed cleanly end-to-end - this is
                # our confirmation the connection is genuinely alive.
                self._last_success_time = time.time()

                if got_new_mail:
                    unread_messages = self.fetch_unread()
                    if unread_messages and self._on_message_callback:
                        self._on_message_callback(unread_messages)
                return got_new_mail or just_reconnected

            except (socket.timeout, socket.error, Exception) as err:
                logger.warning(f"⚠️ [{mask_email(self.email)}] Network drop detected during idle window: {err}")
                try:
                    self.client.idle_done()
                except:
                    pass
                self.disconnect()
                return False

    def start_idle_listener(self, callback: Callable[[List[Any]], Any]):
        """Runs the continuous IMAP IDLE real-time event pipeline."""
        self._on_message_callback = callback
        self._running = True
        
        logger.info(f"📡 [{mask_email(self.email)}] Starting IMAP IDLE listener (with sleep/wake protection)...")
        
        while self._running:
            try:
                with self._lock:
                    # 🐛 FIX: same wall-clock backstop as idle_once() - don't
                    # trust is_connected() alone to catch a socket that went
                    # silently dead across a sleep/wake cycle.
                    stale = (time.time() - self._last_success_time) > MAX_STALE_SECONDS
                    if stale and self.client is not None:
                        logger.warning(
                            f"⏱️ [{mask_email(self.email)}] No confirmed-good IDLE cycle in "
                            f"{MAX_STALE_SECONDS}s - forcing reconnect (likely a sleep/wake stale socket)."
                        )
                        self.disconnect()

                    # ✅ MINIMAL CHANGE: Proactively check and recover connection health on wake up
                    just_reconnected = False
                    if not self.is_connected():
                        logger.info(f"🔄 [{mask_email(self.email)}] Re-establishing broken connection context...")
                        if not self.connect():
                            time.sleep(10)
                            continue
                        just_reconnected = True

                    # 🐛 FIX: IDLE only reports mail that arrives while a
                    # session is actively idling - it has no knowledge of
                    # mail that already exists on the server when a fresh
                    # session starts. After hours offline (laptop asleep),
                    # that backlog would otherwise sit invisible forever.
                    # Do one explicit catch-up check right after reconnecting.
                    if just_reconnected:
                        logger.info(f"📬 [{mask_email(self.email)}] Running post-reconnect catch-up scan for mail missed while offline...")
                        catchup_messages = self.fetch_unread()
                        if catchup_messages:
                            logger.info(f"📥 [{mask_email(self.email)}] Catch-up scan found {len(catchup_messages)} unread message(s).")
                            if self._on_message_callback:
                                self._on_message_callback(catchup_messages)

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
                    self._last_success_time = time.time()
                    
                    if self._pending_notification:
                        self._pending_notification = False
                        unread_messages = self.fetch_unread()
                        if unread_messages and self._on_message_callback:
                            self._on_message_callback(unread_messages)

            except (socket.timeout, socket.error, Exception) as err:
                logger.warning(f"⚠️ [{mask_email(self.email)}] Network drop detected during sleep/wake transition: {err}")
                try:
                    self.client.idle_done()
                except:
                    pass
                self.disconnect()
                time.sleep(5)

    def disconnect(self):
        """Disconnect safely from the server."""
        with self._lock:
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
        with self._lock:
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


def get_all_imap_credentials() -> List[Dict[str, str]]:
    """Parse one or more comma-separated Gmail accounts from config.env.

    GMAIL_EMAIL and GMAIL_APP_PASSWORD are matched positionally by comma-split
    order, e.g.:
        GMAIL_EMAIL=john.smith@gmail.com,david.biden@gmail.com
        GMAIL_APP_PASSWORD=app_pw_for_john,app_pw_for_david

    The number of accounts actually used is capped by the current license
    tier (see LICENSE_TIER_MAX_ACCOUNTS) - extra accounts beyond the cap are
    dropped with a warning, keeping the first N in config.env order.
    """
    emails_raw = get_secret("GMAIL_EMAIL", "") or ""
    passwords_raw = get_secret("GMAIL_APP_PASSWORD", "") or ""
    imap_server = os.getenv("GMAIL_IMAP_SERVER", "imap.gmail.com")

    emails = [e.strip() for e in emails_raw.split(",") if e.strip()]
    passwords = [p.strip() for p in passwords_raw.split(",") if p.strip()]

    if not emails or not passwords:
        logger.warning("⚠️ GMAIL_EMAIL or GMAIL_APP_PASSWORD not set in config.env")
        return []

    if len(emails) != len(passwords):
        logger.error(
            f"❌ GMAIL_EMAIL has {len(emails)} address(es) but GMAIL_APP_PASSWORD has "
            f"{len(passwords)} password(s) - they must be comma-separated 1:1 in the "
            "same order. Refusing to guess pairings; only using the safely-matched prefix."
        )
        n = min(len(emails), len(passwords))
        emails, passwords = emails[:n], passwords[:n]

    max_accounts = _get_license_max_accounts()
    if len(emails) > max_accounts:
        dropped = [mask_email(e) for e in emails[max_accounts:]]
        logger.warning(
            f"⚠️ {len(emails)} Gmail account(s) configured in config.env, but your current "
            f"license tier allows a maximum of {max_accounts}. Using the first "
            f"{max_accounts} account(s) in config.env order; ignoring: {', '.join(dropped)}"
        )
        emails = emails[:max_accounts]
        passwords = passwords[:max_accounts]

    return [
        {"email": e, "app_password": p, "imap_server": imap_server}
        for e, p in zip(emails, passwords)
    ]


def get_imap_credentials() -> Optional[Dict[str, str]]:
    """Backward-compatible: returns just the first configured account's credentials."""
    creds = get_all_imap_credentials()
    return creds[0] if creds else None


# ─── Multi-account registry ────────────────────────────────────────────────

_imap_clients: Dict[str, "GmailIMAPClient"] = {}  # keyed by real email address


def get_imap_clients(force_reconnect: bool = False) -> List["GmailIMAPClient"]:
    """Get or create IMAP clients for every configured (license-permitted) account."""
    global _imap_clients

    if force_reconnect:
        reset_imap_clients()

    if not _imap_clients:
        for creds in get_all_imap_credentials():
            _imap_clients[creds["email"]] = GmailIMAPClient(
                email=creds["email"],
                app_password=creds["app_password"],
                imap_server=creds["imap_server"],
            )
        if _imap_clients:
            logger.info(
                f"📇 Configured {len(_imap_clients)} Gmail account(s): "
                + ", ".join(mask_email(e) for e in _imap_clients)
            )

    return list(_imap_clients.values())


def get_imap_client(email: Optional[str] = None, force_reconnect: bool = False) -> Optional["GmailIMAPClient"]:
    """Backward-compatible single-client accessor.

    - If `email` is given, returns that specific account's client.
    - Otherwise returns the first configured account's client (legacy
      single-account callers keep working unchanged).
    """
    clients = get_imap_clients(force_reconnect=force_reconnect)
    if not clients:
        return None
    if email:
        return _imap_clients.get(email)
    return clients[0]


def reset_imap_clients():
    """Reset all IMAP client state."""
    global _imap_clients
    for client in _imap_clients.values():
        try:
            client.stop()
        except:
            pass
    _imap_clients = {}


def reset_imap_client():
    """Backward-compatible alias for reset_imap_clients()."""
    reset_imap_clients()