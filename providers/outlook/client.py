"""Outlook.com IMAP transport authenticated using Microsoft OAuth."""
from __future__ import annotations

import imaplib
import logging
import ssl

from imapclient import IMAPClient

from providers.imap.client import StandardImapClient, _uidvalidity
from providers.outlook.credentials import OutlookCredentialAdapter
from utils.credential_store import Account, AccountAuthError, CredentialStore
from utils.privacy import mask_email

logger = logging.getLogger(__name__)
HOST = "outlook.office365.com"


class OutlookImapClient(StandardImapClient):
    def __init__(self, account: Account, *, store: CredentialStore | None = None,
                 candidate_token: str | None = None):
        super().__init__(account, store=store)
        self._adapter = OutlookCredentialAdapter()
        self._candidate_token = candidate_token

    def connect(self) -> bool:
        with self._lock:
            if self.client is not None:
                self.disconnect()
            try:
                if self._candidate_token is not None:
                    token = self._candidate_token
                else:
                    account, token = self._store.login(self._adapter, self._account.account_id)
                    self._account = account
                if not token:
                    raise AccountAuthError("Microsoft returned no access token.")
                self.client = IMAPClient(HOST, port=993, ssl=True, ssl_context=ssl.create_default_context(), timeout=30)
                self.client.oauth2_login(self.email, token)
                _uidvalidity(self.client.select_folder("INBOX", readonly=True))
                self.auth_error = None
                return True
            except (AccountAuthError, OSError, ValueError, imaplib.IMAP4.error) as exc:
                self.auth_error = "Outlook connection failed; check connectivity, IMAP access or reconnect."
                logger.warning("Outlook connection failed for %s (%s).", mask_email(self.email), type(exc).__name__)
                if self.client is not None:
                    try:
                        self.client.shutdown()
                    except (OSError, imaplib.IMAP4.error):
                        logger.warning("Could not close the failed Outlook connection.")
                    self.client = None
                return False

    def is_connected(self) -> bool:
        if self._candidate_token is not None:
            if self.client is None:
                return False
            try:
                self.client.noop()
                return True
            except (OSError, imaplib.IMAP4.error):
                return False
        return super().is_connected()
