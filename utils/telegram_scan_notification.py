"""Send automatic scan reports without relying on the bot's event loop."""
from __future__ import annotations

import http.client
import json
import logging
import re
from typing import Any, Callable, Dict, Iterable

logger = logging.getLogger(__name__)


def _send_telegram(token: str, user_id: str, text: str) -> bool:
    """Return true only when Telegram acknowledges a sendMessage request."""
    connection = http.client.HTTPSConnection("api.telegram.org", timeout=15)
    try:
        body = json.dumps({"chat_id": user_id, "text": text}, ensure_ascii=True)
        connection.request("POST", f"/bot{token}/sendMessage", body,
                           {"Content-Type": "application/json"})
        response = connection.getresponse()
        data = json.loads(response.read())
        return (200 <= response.status < 300 and isinstance(data, dict)
                and data.get("ok") is True and isinstance(data.get("result"), dict)
                and isinstance(data["result"].get("message_id"), int))
    finally:
        connection.close()


def _chunks(text: str, limit: int = 3500) -> Iterable[str]:
    """Split below Telegram's limit, accounting for UTF-16 surrogate pairs."""
    start = units = 0
    for index, char in enumerate(text):
        size = 2 if ord(char) > 0xFFFF else 1
        if units + size > limit:
            yield text[start:index]
            start, units = index, 0
        units += size
    if start < len(text):
        yield text[start:]


def _status(item: Dict[str, Any], fields: tuple[str, ...], true_text: str,
            false_text: str) -> str:
    for field in fields:
        value = item.get(field)
        if value is True:
            return true_text
        if value is False:
            return false_text
        if isinstance(value, str) and value.strip():
            return value.strip()
    return "unknown"


def _report(result: Dict[str, Any], source: str) -> Iterable[str]:
    accounts = result.get("accounts") or {}
    account_results = accounts.values() if isinstance(accounts, dict) else ()
    issues = sum(1 for account in account_results
                 if not isinstance(account, dict) or account.get("status") != "success")
    scan_status = str(result.get("status") or "unknown")
    if issues and scan_status == "success":
        scan_status = "partial (one or more accounts did not report success)"
    summary = (
        f"Automatic {source} mailbox scan\n"
        f"Scan status: {scan_status}\n"
        f"Emails scanned: {result.get('scanned', 0)}\n"
        f"Receipts saved: {result.get('receipts_saved', 0)}\n"
        f"Expenses total: {result.get('expenses_total', 0)}"
    )
    yield from _chunks(summary)
    items = result.get("processed_emails") or []
    if not items:
        yield "Per-email details were not available for this scan."
        return
    entries = []
    for number, item in enumerate(items, 1):
        if not isinstance(item, dict):
            entries.append(f"Email {number}: details unavailable")
            continue
        receipt = _status(item, ("receipt_status", "receipt_saved"), "saved", "not saved")
        read = _status(item, ("marked_read", "is_read", "read_status"), "read", "unread")
        lines = [f"Email {number}"]
        for label, key in (("Account", "account"), ("From", "sender"),
                           ("Subject", "subject"), ("Received", "received"),
                           ("Category", "category"), ("Action", "action"),
                           ("Reason", "reason"), ("Amount", "amount"), ("Vendor", "vendor")):
            value = item.get(key)
            if value is not None and value != "":
                lines.append(f"{label}: {value}")
        lines.extend((f"Receipt status: {receipt}", f"Read status: {read}"))
        entries.append("\n".join(lines))
    yield from _chunks("\n\n".join(entries))


class TelegramScanNotifier:
    """Send only to the configured Telegram user, with no background bot dependency."""

    def __init__(self, token: str | None, user_id: str | None,
                 transport: Callable[[str, str, str], bool] = _send_telegram):
        self._token = str(token or "").strip()
        self._user_id = str(user_id or "").strip()
        self._transport = transport

    def __call__(self, result: Dict[str, Any], source: str) -> bool:
        if not isinstance(result, dict) or not isinstance(result.get("scanned"), (int, float)) or result["scanned"] <= 0:
            return False
        if not self._token or not re.fullmatch(r"[1-9][0-9]*", self._user_id):
            logger.warning("Automatic Telegram report not sent: configure TELEGRAM_BOT_TOKEN and a valid TELEGRAM_USER_ID.")
            return False
        sent = 0
        try:
            for text in _report(result, source):
                if not self._transport(self._token, self._user_id, text):
                    logger.error("Automatic Telegram report delivery failed after %d message(s); report may be incomplete.", sent)
                    return False
                sent += 1
        except Exception:
            # HTTP errors and transport exceptions may contain the bot token or email content.
            logger.error("Automatic Telegram report delivery failed after %d message(s); report may be incomplete.", sent)
            return False
        logger.debug("Automatic Telegram report delivered (%d message(s)).", sent)
        return True