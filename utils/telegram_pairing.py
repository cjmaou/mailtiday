"""One-time pairing: proves the Telegram user can also read this PC, then saves their ID in the vault."""
from __future__ import annotations

import hmac
import os
import secrets
from pathlib import Path

from utils.secrets_vault import get_secret, set_secret

SECRET_NAME = "TELEGRAM_USER_ID"
CODE_FILE = Path.home() / ".gmail_agent" / "telegram_pairing_code.txt"
MAX_ATTEMPTS = 5


class Pairing:
    def __init__(self, configured_id=None):
        self.owner_id = str(configured_id or get_secret(SECRET_NAME) or "").strip()
        self._code = ""
        self._failures = 0
        if not self.owner_id:
            self._new_code()

    def _new_code(self) -> None:
        self._code, self._failures = secrets.token_hex(4), 0
        CODE_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        CODE_FILE.write_text(self._code, encoding="utf-8")
        os.chmod(CODE_FILE, 0o600)
        print(f"Telegram setup: send your bot  /start {self._code}  (also saved in {CODE_FILE})")

    def is_owner(self, user_id) -> bool:
        return bool(self.owner_id) and str(user_id) == self.owner_id

    def claim(self, user_id, code: str) -> bool:
        """Save user_id as owner if the code is right. Raises if the vault cannot save it."""
        if self.owner_id:
            return False
        if not hmac.compare_digest(code.strip().lower().encode(), self._code.encode()):
            self._failures += 1
            if self._failures >= MAX_ATTEMPTS:
                self._new_code()
            return False
        set_secret(SECRET_NAME, str(user_id))
        self.owner_id, self._code = str(user_id), ""
        CODE_FILE.unlink(missing_ok=True)
        return True
