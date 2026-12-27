from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional

from .state import GmailState
from .helpers import get_header, get_email_body
from gmail.category_config import get_category_config
from .review_queue import ReviewQueue, should_flag_for_review
from .generate_gate import GenerateGate
from utils.license import get_license

logger = logging.getLogger(__name__)


def find_saved_receipt(receipts_dir: Path, email_id: str, account: str) -> Optional[Path]:
    """Find a receipt from this email, including receipts from older releases."""
    if not email_id:
        return None
    for path in Path(receipts_dir).glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            metadata = data.get("metadata", {})
            saved_id = metadata.get("emailId") or data.get("email_id")
            saved_account = metadata.get("account") or data.get("account")
            if saved_id == email_id and (not saved_account or saved_account == account):
                return path
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    return None


_TICKER_LIKE_RE = re.compile(r"^[A-Z]{1,5}$")
_OPTION_CONTRACT_RE = re.compile(
    r"^[A-Z]{1,5}[_\s]\d{1,2}[_/]\d{1,2}[_/]"
    r"\d{2,4}[_\s]\d+[_.]?\d*[_\s]?[CP]?$"
)
_DIGITS_ONLY_RE = re.compile(r"^[\d*xX#\s]+$")
_MASK_ARTIFACT_RE = re.compile(r"[A-Z]{1,}x{2,}[A-Z]{1,}")

_STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "it",
    "this", "that", "to", "of", "in", "on", "for", "how",
    "what", "why", "when", "where", "who", "which", "and",
    "or", "but", "not", "no", "do", "does", "did", "can",
    "could", "would", "should", "will", "shall", "if",
    "as", "by", "with", "from", "at", "be", "been",
    "being", "you", "your", "we", "they", "he", "she",
    "there", "here", "so", "than", "then", "just", "get",
    "got",
}

_NON_MERCHANT_INSTITUTIONS = {
    "schwab",
    "charles schwab",
    "fidelity",
    "vanguard",
    "td ameritrade",
    "robinhood",
    "etrade",
    "e*trade",
    "merrill lynch",
    "merrill edge",
    "edward jones",
    "raymond james",
    "interactive brokers",
    "webull",
    "wealthsimple",
    "questrade",
    "ally invest",
}

_TRADE_CONFIRMATION_RE = re.compile(
    r"status change of a transaction|trade confirmation|order execution"
    r"|\(buy\)|\(sell\)|\(bought\)|\(sold\)"
    r"|shares (bought|sold|executed)|settlement date"
    r"|action:\s*(bought|sold)|principal amount",
    re.IGNORECASE,
)

_INCOMING_FUNDS_RE = re.compile(
    r"deposit (notice|alert|confirmation)"
    r"|funds (have been |were )?deposited"
    r"|account (has been |was )?credited"
    r"|direct deposit|payment received",
    re.IGNORECASE,
)


def _looks_like_sentence_fragment(vendor: str) -> bool:
    words = re.findall(r"[a-zA-Z']+", (vendor or "").lower())

    if len(words) < 3:
        return False

    stop_count = sum(1 for word in words if word in _STOPWORDS)
    return stop_count / len(words) >= 0.5


def _is_known_non_merchant_institution(vendor: str) -> bool:
    normalized = re.sub(
        r"[^a-z ]",
        "",
        (vendor or "").lower(),
    ).strip()

    return (
        normalized in _NON_MERCHANT_INSTITUTIONS
        or any(
            institution in normalized
            for institution in _NON_MERCHANT_INSTITUTIONS
        )
    )


def _is_trade_confirmation(*texts: str) -> bool:
    return any(
        _TRADE_CONFIRMATION_RE.search(text or "")
        for text in texts
    )


def _is_incoming_funds_notice(*texts: str) -> bool:
    return any(
        _INCOMING_FUNDS_RE.search(text or "")
        for text in texts
    )


def _appears_in_source(candidate: str, haystack: str) -> bool:
    normalized_candidate = re.sub(
        r"[^A-Za-z0-9]",
        "",
        candidate or "",
    ).lower()

    normalized_haystack = re.sub(
        r"[^A-Za-z0-9]",
        "",
        haystack or "",
    ).lower()

    if len(normalized_candidate) < 3:
        return True

    return normalized_candidate in normalized_haystack


def _resolve_transaction_date(
    raw_date: str,
    msg,
) -> tuple[str, bool]:
    """Prefer a valid transaction date, then received date, then today."""
    today = datetime.now().date()
    candidate = (raw_date or "").strip()[:10]

    if candidate:
        try:
            parsed = datetime.strptime(
                candidate,
                "%Y-%m-%d",
            ).date()

            if parsed <= today:
                return parsed.strftime("%Y-%m-%d"), False

            logger.warning(
                "Extracted transaction date %r is in the future; "
                "falling back to the email received date",
                candidate,
            )
        except (ValueError, TypeError):
            logger.debug(
                "Invalid extracted date %r; "
                "falling back to received date",
                candidate,
            )

    received_header = get_header(msg, "Date") if msg else ""

    if received_header:
        try:
            from email.utils import parsedate_to_datetime

            received = parsedate_to_datetime(received_header)

            if received is not None:
                received_date = received.date()

                if received_date <= today:
                    return (
                        received_date.strftime("%Y-%m-%d"),
                        True,
                    )
        except Exception:
            logger.debug(
                "Could not parse email Date header %r; "
                "falling back to today",
                received_header,
            )

    return today.strftime("%Y-%m-%d"), True


def is_valid_vendor(
    vendor: str,
    subject: str = "",
    body: str = "",
) -> bool:
    vendor = (vendor or "").strip()

    if not vendor or vendor.lower() == "unknown":
        return False

    if _DIGITS_ONLY_RE.match(vendor):
        return False

    if (
        _TICKER_LIKE_RE.match(vendor)
        or _OPTION_CONTRACT_RE.match(vendor.replace(" ", "_"))
    ):
        return False

    if _MASK_ARTIFACT_RE.search(vendor):
        return False

    if _looks_like_sentence_fragment(vendor):
        return False

    if _is_known_non_merchant_institution(vendor):
        return False

    if subject and vendor.lower() == subject.strip().lower():
        return False

    if not _appears_in_source(vendor, f"{subject} {body}"):
        return False

    return True


class TransactionContext:
    """Local receipt-generation state; Gmail mutations use the port."""

    def __init__(
        self,
        item: Dict,
        gmail_agent,
        settings,
        llm_client,
    ):
        self.item = item
        self.gmail_agent = gmail_agent
        self.settings = settings
        self.llm_client = llm_client

        self.email_id: str = ""
        self.sender: str = ""
        self.subject: str = ""
        self.body: str = ""
        self.bank_code: str = "GEN"
        self.vendor: str = ""
        self.amount: float = 0.0
        self.date: str = ""
        self.date_used_fallback: bool = False
        self.card: str = ""
        self.description: str = ""
        self.transaction_type: str = ""

        self.category: str = item.get("primary_category", "")
        self.action: str = item.get("action", "")

        self.receipt_path: Optional[str] = None
        self.should_skip: bool = False
        self.skip_reason: str = ""
        self.marked_read: bool = False

    def mark_skip(self, reason: str):
        self.should_skip = True
        self.skip_reason = reason
        self.item["receipt_status"] = reason
        logger.debug("Skipping: %s", reason)

    def mark_read(self):
        """Deprecated compatibility no-op; gmail.action owns mailbox mutations."""
        return None


class CategoryValidationHandler:
    """Only YAML-configured receipt categories with generate and amount > 0 qualify."""

    def handle(self, context: TransactionContext) -> bool:
        config = get_category_config()
        category = context.category
        action = context.action
        amount = context.item.get("amount", 0)

        if (
            category in config.get_generate_categories()
            and action == "generate"
            and amount > 0
        ):
            logger.debug(
                "Valid receipt category: %s amount=%s",
                category,
                amount,
            )
            return self._process_purchase(context)

        context.mark_skip(
            f"Category: {category}, action: {action} "
            "-> READ (no expense)"
        )
        context.mark_read()
        return False

    def _process_purchase(
        self,
        context: TransactionContext,
    ) -> bool:
        msg = context.item.get("msg", {})

        context.email_id = (
            context.item.get("id", "")
            or msg.get("id", "unknown")
        )
        context.sender = get_header(msg, "From")
        context.subject = get_header(msg, "Subject")
        context.body = get_email_body(msg, 4000)

        context.vendor = context.item.get("vendor", "Unknown")
        context.amount = context.item.get("amount", 0.0)
        context.date, context.date_used_fallback = (
            _resolve_transaction_date(
                context.item.get("date", ""),
                msg,
            )
        )
        context.description = context.item.get("description", "")

        raw_card = str(
            context.item.get("card_last4", "0000")
        ).strip()
        clean_card = re.sub(r"\D", "", raw_card)

        card_candidate = (
            clean_card
            if len(clean_card) == 4 and clean_card != "0000"
            else "0000"
        )

        if (
            card_candidate != "0000"
            and card_candidate not in context.body
            and card_candidate not in context.subject
        ):
            logger.warning(
                "Extracted card suffix does not appear "
                "in the source email; discarding it"
            )
            card_candidate = "0000"

        context.card = card_candidate

        logger.debug(
            "Using first-pass extraction for email %s",
            context.email_id,
        )

        if not is_valid_vendor(
            context.vendor,
            context.subject,
            context.body,
        ):
            reason = (
                f"Rejected implausible vendor {context.vendor!r} "
                "(likely misclassification)"
            )
            context.mark_skip(reason)

            if should_flag_for_review(
                context.item,
                guardrail_failed=True,
            ):
                account_email = getattr(
                    context.gmail_agent,
                    "email",
                    "",
                )
                ReviewQueue.enqueue(
                    context.item,
                    account_email=account_email,
                    reason=f"guardrail: {reason}",
                    body=context.body,
                )

            return False

        if _is_trade_confirmation(
            context.subject,
            context.body,
            context.description,
        ):
            context.mark_skip(
                f"Rejected: {context.vendor!r} looks like "
                "a securities trade confirmation, not a purchase"
            )
            return False

        if _is_incoming_funds_notice(
            context.subject,
            context.body,
            context.description,
        ):
            context.mark_skip(
                f"Rejected: {context.vendor!r} looks like "
                "an incoming-funds notice, not a purchase"
            )
            return False

        receipts_dir = Path(context.settings.receipts_dir)

        try:
            date_str = datetime.strptime(
                context.date[:10],
                "%Y-%m-%d",
            ).strftime("%Y%m%d")
        except (ValueError, TypeError):
            date_str = datetime.now().strftime("%Y%m%d")

        if receipts_dir.exists():
            for existing_file in receipts_dir.glob(
                f"{date_str}_*.json"
            ):
                try:
                    with existing_file.open(
                        "r",
                        encoding="utf-8",
                    ) as receipt_file:
                        existing_data = json.load(receipt_file)

                    if abs(
                        existing_data.get("amount", 0.0)
                        - context.amount
                    ) < 0.01:
                        logger.debug(
                            "Skipping duplicate alert: %.2f "
                            "already captured via %s",
                            context.amount,
                            existing_file.name,
                        )
                        context.mark_skip("Possible duplicate receipt; no new receipt saved")
                        return False
                except Exception as error:
                    logger.debug(
                        "Error checking deduplication file %s: %s",
                        existing_file,
                        error,
                    )

        if context.amount <= 0:
            context.mark_skip(
                "Validation failed: no valid transaction amount"
            )
            return False

        return self._generate_receipt(context)

    def _generate_receipt(
        self,
        context: TransactionContext,
    ) -> bool:
        if not get_license().allows("receipts"):
            context.mark_skip("Estimated expense records require a MailTiday Pro license")
            return False

        if context.amount <= 0:
            context.mark_skip(
                f"No amount found (amount={context.amount})"
            )
            context.mark_read()
            return False

        receipts_dir = Path(context.settings.receipts_dir)
        receipts_dir.mkdir(parents=True, exist_ok=True)

        clean_vendor = re.sub(
            r"[^A-Za-z0-9]",
            "_",
            str(context.vendor),
        )[:30]
        clean_vendor = (
            re.sub(r"_+", "_", clean_vendor).strip("_")
            or "Unknown"
        )

        try:
            date_obj = datetime.strptime(
                context.date[:10],
                "%Y-%m-%d",
            )
            date_str = date_obj.strftime("%Y%m%d")
        except (ValueError, TypeError):
            date_str = datetime.now().strftime("%Y%m%d")

        card_suffix = (
            context.card if context.card != "0000" else "****"
        )
        receipt_number = (
            f"GEN{date_str}-{card_suffix}-"
            f"{int(context.amount * 100):03d}"
        )

        filename = f"{date_str}_{clean_vendor}.json"
        filename = re.sub(r"_{2,}", "_", filename)
        filepath = receipts_dir / filename

        counter = 1
        while filepath.exists():
            filename = (
                f"{date_str}_{clean_vendor}_{counter}.json"
            )
            filepath = receipts_dir / filename
            counter += 1

        receipt_data = {
            "receiptNumber": receipt_number,
            "type": "PURCHASE",
            "vendor": context.vendor,
            "date": (
                context.date[:10]
                if context.date
                else datetime.now().strftime("%Y-%m-%d")
            ),
            "amount": round(context.amount, 2),
            "card": (
                f"****{context.card}"
                if context.card != "0000"
                else "____"
            ),
            "description": (
                context.description
                if context.description
                else None
            ),
            "metadata": {
                "extractionMethod": context.item.get("extraction_method", "LLM"),
                "generated": datetime.now().isoformat() + "Z",
                "originalEmail": (
                    context.subject
                    if context.subject
                    else "Unknown"
                ),
                "emailId": context.email_id,
                "account": context.item.get("account", ""),
            },
        }

        with filepath.open(
            "w",
            encoding="utf-8",
        ) as receipt_file:
            json.dump(
                receipt_data,
                receipt_file,
                indent=2,
                ensure_ascii=False,
            )

        context.receipt_path = str(filepath)
        context.item["receipt_saved"] = True
        context.item["receipt_status"] = "saved"

        logger.debug(
            "Generated receipt: %s (%.2f) - #: %s",
            filename,
            context.amount,
            receipt_number,
        )
        context.mark_read()

        if (
            context.date_used_fallback
            and should_flag_for_review(
                context.item,
                guardrail_failed=True,
            )
        ):
            account_email = getattr(
                context.gmail_agent,
                "email",
                "",
            )
            ReviewQueue.enqueue(
                context.item,
                account_email=account_email,
                reason=(
                    "date fallback used - resolved to "
                    f"{context.date} from the email's "
                    "received date, not an extracted "
                    "transaction date"
                ),
                body=context.body,
            )

        return True


class TransactionProcessor:
    """Generate local receipts; mail flag changes use the Gmail port."""

    def __init__(self, gmail_agent, settings, llm_client):
        self.gmail_agent = gmail_agent
        self.settings = settings
        self.llm_client = llm_client

    def process_item(self, item: Dict) -> Optional[Dict]:
        if item.get("action") == "generate" and not get_license().allows("receipts"):
            logger.debug("Estimated expense records require a MailTiday Pro license")
            item["receipt_saved"] = False
            item["receipt_status"] = "not saved: receipt generation requires Pro"
            return None

        context = TransactionContext(
            item,
            self.gmail_agent,
            self.settings,
            self.llm_client,
        )

        logger.debug(
            "Processing: category=%s, action=%s",
            context.category,
            context.action,
        )

        config = get_category_config()
        if (
            context.category in config.get_generate_categories()
            and context.action == "generate"
        ):
            item["receipt_saved"] = False
            amount = item.get("amount", 0)

            if amount > 0:
                handler = CategoryValidationHandler()
                handler.handle(context)

                if context.receipt_path:
                    return {
                        "vendor": context.vendor,
                        "amount": context.amount,
                        "path": context.receipt_path,
                        "bank": "GEN",
                        "type": "PURCHASE",
                    }
                return None
            item["receipt_status"] = "not saved: no valid amount"
            return None

        logger.debug(
            "Skipping mailbox mutation in receipt generator: %s -> %s",
            context.category,
            context.action,
        )
        return None


def create_generate_node(settings, gmail_agent, llm_client):
    """Generate receipts locally from first-pass classification."""

    def generate_receipts(state: GmailState) -> Dict:
        logger.debug(
            "gmail.generate: generating bank transaction receipts"
        )

        processor = TransactionProcessor(
            gmail_agent,
            settings,
            llm_client,
        )
        generated = []
        paths = list(state.get("receipt_paths", []))

        for item in state.get("classified", []):
            try:
                if str(item.get("action", "")).lower() == "generate":
                    account = item.get("account") or getattr(gmail_agent, "email", "") or "profile"
                    item["account"] = account
                    existing = find_saved_receipt(settings.receipts_dir, str(item.get("id") or ""), account)
                    if existing:
                        item.update(action="keep", receipt_saved=True, receipt_status="already saved")
                        continue
                    msg = item.get("msg")
                    GenerateGate(account_id=account).apply(
                        item, str(item.get("subject", "")), get_email_body(msg, 4000) if msg else ""
                    )
                    item["_generate_gate_checked"] = True
                result = processor.process_item(item)

                if result:
                    generated.append(result)
                    paths.append(result["path"])
                elif item.get("action") == "generate" and item.get("receipt_saved") is not True:
                    reason = item.get("receipt_status") or "receipt generation failed"
                    item.update(action="keep", needs_review=True, requires_action=True,
                                review_reason=reason)
            except Exception as error:
                if item.get("action") == "generate" and item.get("receipt_saved") is not True:
                    item["receipt_saved"] = False
                    item["receipt_status"] = "not saved: processing error"
                    item.update(action="keep", needs_review=True, requires_action=True,
                                review_reason="receipt generation failed")
                logger.error(
                    "Error processing item: %s",
                    error,
                    exc_info=True,
                )

        return {
            "generated_receipts": generated,
            "receipt_paths": paths,
        }

    return generate_receipts