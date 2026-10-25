from __future__ import annotations
# gmail/generate.py - Reusing first-pass extraction values securely

import logging
import re
import json
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional, List, Any

from .state import GmailState
from .helpers import (
    get_header, get_email_body,
    mark_email_read, extract_amount_from_text
)
from gmail.category_config import get_category_config
from .review_queue import ReviewQueue, should_flag_for_review

logger = logging.getLogger(__name__)


# ============================================================================
# Vendor Validity Guard (defense-in-depth backstop against misclassification)
# ============================================================================

# Bare ticker/option symbols that sometimes get extracted as "vendor" from
# investment price-alert or brokerage emails. These are never real merchants.
_TICKER_LIKE_RE = re.compile(r'^[A-Z]{1,5}$')
_OPTION_CONTRACT_RE = re.compile(
    r'^[A-Z]{1,5}[_\s]\d{1,2}[_/]\d{1,2}[_/]\d{2,4}[_\s]\d+[_.]?\d*[_\s]?[CP]?$'
)
_DIGITS_ONLY_RE = re.compile(r'^[\d*xX#\s]+$')  # bare or masked account/card numbers, e.g. "3220", "********3220"
_MASK_ARTIFACT_RE = re.compile(r'[A-Z]{1,}x{2,}[A-Z]{1,}')  # e.g. "CHxxMR" — card-mask syntax leaking into vendor

_STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "it", "this", "that", "to",
    "of", "in", "on", "for", "how", "what", "why", "when", "where", "who",
    "which", "and", "or", "but", "not", "no", "do", "does", "did", "can",
    "could", "would", "should", "will", "shall", "if", "as", "by", "with",
    "from", "at", "be", "been", "being", "you", "your", "we", "they", "he",
    "she", "there", "here", "so", "than", "then", "just", "get", "got",
}


def _looks_like_sentence_fragment(vendor: str) -> bool:
    words = re.findall(r"[a-zA-Z']+", (vendor or "").lower())
    if len(words) < 3:
        return False
    stop_count = sum(1 for w in words if w in _STOPWORDS)
    return (stop_count / len(words)) >= 0.5


_NON_MERCHANT_INSTITUTIONS = {
    "schwab", "charles schwab", "fidelity", "vanguard", "td ameritrade",
    "robinhood", "etrade", "e*trade", "merrill lynch", "merrill edge",
    "edward jones", "raymond james", "interactive brokers", "webull",
    "wealthsimple", "questrade", "ally invest",
}


def _is_known_non_merchant_institution(vendor: str) -> bool:
    v = re.sub(r'[^a-z ]', '', (vendor or '').lower()).strip()
    return v in _NON_MERCHANT_INSTITUTIONS or any(
        inst in v for inst in _NON_MERCHANT_INSTITUTIONS
    )


_TRADE_CONFIRMATION_RE = re.compile(
    r'status change of a transaction|trade confirmation|order execution'
    r'|\(buy\)|\(sell\)|\(bought\)|\(sold\)|shares (bought|sold|executed)|settlement date'
    r'|action:\s*(bought|sold)|principal amount',
    re.IGNORECASE
)


def _is_trade_confirmation(*texts: str) -> bool:
    return any(_TRADE_CONFIRMATION_RE.search(t or '') for t in texts)


_INCOMING_FUNDS_RE = re.compile(
    r'deposit (notice|alert|confirmation)|funds (have been |were )?deposited'
    r'|account (has been |was )?credited|direct deposit|payment received',
    re.IGNORECASE
)


def _is_incoming_funds_notice(*texts: str) -> bool:
    return any(_INCOMING_FUNDS_RE.search(t or '') for t in texts)


def _appears_in_source(candidate: str, haystack: str) -> bool:
    """Loose provenance check, ignoring case/punctuation/whitespace: does a
    normalized version of `candidate` occur in `haystack`? Catches fields
    pulled in from a different email (cached template, prompt example, or a
    previously-processed email) rather than the one actually being written
    to a receipt right now."""
    norm_candidate = re.sub(r'[^A-Za-z0-9]', '', candidate or '').lower()
    norm_haystack = re.sub(r'[^A-Za-z0-9]', '', haystack or '').lower()
    if len(norm_candidate) < 3:
        return True  # too short to meaningfully check, don't false-flag
    return norm_candidate in norm_haystack


def _resolve_transaction_date(raw_date: str, msg) -> tuple[str, bool]:
    """Return (date_str, used_fallback) - a safe 'YYYY-MM-DD' transaction
    date that's never a future date, plus whether a fallback had to be
    used (i.e. the extracted date was missing/invalid/future). Callers can
    treat used_fallback=True as a signal worth surfacing for review, since
    it means the raw extraction didn't hold up to a sanity check.

    Precedence:
      1. The LLM-extracted date, if it parses AND is not in the future.
      2. The email's own received date (its Date header) - NOT today's
         date - if the extracted date is missing, unparseable, or future.
      3. Today's date, as an absolute last resort (only if the Date header
         itself is missing or unparseable too).

    This exists because "date" as extracted by the classifier is sometimes
    actually a payment due date, statement cutoff, or other future-dated
    deadline mentioned in the email body rather than the real transaction
    date (see categories.yaml's extraction guardrail #4). Trusting it
    blindly previously produced a real receipt filed under a September
    2026 due date pulled straight from a credit card statement email. The
    previous fallback-on-parse-failure here was also `datetime.now()`
    rather than the email's received date, which is wrong for the same
    reason: "today" (whenever this script happens to run) is not when the
    purchase happened.
    """
    today = datetime.now().date()

    candidate = (raw_date or "").strip()[:10]
    if candidate:
        try:
            parsed = datetime.strptime(candidate, "%Y-%m-%d").date()
            if parsed <= today:
                return parsed.strftime("%Y-%m-%d"), False
            logger.warning(
                f"⚠️ Extracted transaction date '{candidate}' is in the future - discarding it "
                f"(likely a due date/deadline mentioned in the email, not the actual transaction date) "
                f"and falling back to the email's received date."
            )
        except (ValueError, TypeError):
            logger.debug(f"Extracted date '{candidate}' did not parse as YYYY-MM-DD - falling back to received date.")

    received_header = get_header(msg, "Date") if msg else ""
    if received_header:
        try:
            from email.utils import parsedate_to_datetime
            received = parsedate_to_datetime(received_header)
            if received is not None:
                received_date = received.date()
                if received_date <= today:
                    return received_date.strftime("%Y-%m-%d"), True
        except Exception:
            logger.debug(f"Could not parse email Date header '{received_header}' - falling back to today.")

    return today.strftime("%Y-%m-%d"), True


def is_valid_vendor(vendor: str, subject: str = "", body: str = "") -> bool:
    """Reject vendor values that are structurally unlikely to be a real
    merchant, even if the upstream classifier said this was a transaction.
    This is a last-resort guard: it does not replace correct classification,
    it just stops a bad extraction from becoming a receipt."""
    v = (vendor or "").strip()
    if not v or v.lower() == "unknown":
        return False
    if _DIGITS_ONLY_RE.match(v):
        return False
    if _TICKER_LIKE_RE.match(v) or _OPTION_CONTRACT_RE.match(v.replace(" ", "_")):
        return False
    if _MASK_ARTIFACT_RE.search(v):
        return False
    if _looks_like_sentence_fragment(v):
        return False
    if _is_known_non_merchant_institution(v):
        return False
    if subject and v.strip().lower() == subject.strip().lower():
        return False
    # Provenance: the vendor should trace back to this email's own text
    # (subject or body). If it doesn't appear anywhere, it likely leaked in
    # from a different email or a cached/example template.
    if not _appears_in_source(v, f"{subject} {body}"):
        return False
    return True


# ============================================================================
# Transaction Context
# ============================================================================

class TransactionContext:
    """Context object passed through the chain."""
    
    def __init__(self, item: Dict, gmail_agent, settings, llm_client):
        self.item = item
        self.gmail_agent = gmail_agent
        self.settings = settings
        self.llm_client = llm_client
        
        # Extracted data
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
        
        # Category from LLM
        self.category: str = item.get("primary_category", "")
        self.action: str = item.get("action", "")
        
        # Result
        self.receipt_path: Optional[str] = None
        self.should_skip: bool = False
        self.skip_reason: str = ""
        self.marked_read: bool = False
    
    def mark_skip(self, reason: str):
        self.should_skip = True
        self.skip_reason = reason
        logger.info(f"⏭️ Skipping: {reason}")
    
    def mark_read(self):
        if not self.marked_read and self.email_id and self.email_id != "unknown":
            if mark_email_read(self.gmail_agent.service, self.email_id, msg=self.item.get("msg"), item=self.item):
                self.marked_read = True
                logger.info(f"📧 Marked email {self.email_id[:10]}... as read")


# ============================================================================
# Handler: Category Validation (Only FINANCE_TRANSACTION generates)
# ============================================================================

class CategoryValidationHandler:
    """Only allow FINANCE_TRANSACTION with action=generate and amount>0."""
    
    def handle(self, context: TransactionContext) -> bool:
        config = get_category_config()
        category = context.category
        action = context.action
        amount = context.item.get("amount", 0)
        
        if category == "FINANCE_TRANSACTION" and action == "generate" and amount > 0:
            purchase_categories = config.get_purchase_categories()
            if category in purchase_categories:
                logger.info(f"✅ Valid purchase: {category} amount=${amount}")
                return self._process_purchase(context)
        
        context.mark_skip(f"Category: {category}, action: {action} → READ (no expense)")
        context.mark_read()
        return False
    
    def _process_purchase(self, context: TransactionContext) -> bool:
        msg = context.item.get("msg", {})
        context.email_id = context.item.get("id", "") or msg.get("id", "unknown")
        context.sender = get_header(msg, "From")
        context.subject = get_header(msg, "Subject")
        context.body = get_email_body(msg, 4000)
        
        # Direct inheritance from the correct first execution pass payload
        context.vendor = context.item.get("vendor", "Unknown")
        context.amount = context.item.get("amount", 0.0)
        context.date, context.date_used_fallback = _resolve_transaction_date(context.item.get("date", ""), msg)
        context.description = context.item.get("description", "")
        
        raw_card = str(context.item.get("card_last4", "0000")).strip()
        clean_card = re.sub(r'\D', '', raw_card)
        card_candidate = clean_card if len(clean_card) == 4 and clean_card != "0000" else "0000"

        # Card Hallucination Guardrail — a real card suffix must appear
        # verbatim in the source email. If it doesn't, the LLM most likely
        # echoed a digit sequence from its own few-shot examples (this is
        # how a fabricated "****0698" ended up on an unrelated CPF LIFE
        # marketing email) rather than actually reading it from this email.
        if card_candidate != "0000" and card_candidate not in context.body and card_candidate not in context.subject:
            logger.warning(
                f"⚠️ Card suffix '{card_candidate}' does not appear anywhere in the source email "
                f"— treating as hallucinated and discarding."
            )
            card_candidate = "0000"

        context.card = card_candidate

        logger.info(
            f"🧠 Utilizing First-Pass Classify Extraction Payload [Email ID: {context.email_id}]:\n"
            f"   - Vendor: '{context.vendor}'\n"
            f"   - Amount: {context.amount}\n"
            f"   - Card Last 4: '{context.card}'\n"
            f"   - Date Found: '{context.date}'"
        )

        # Vendor Validity Guardrail — reject ticker symbols, option contracts,
        # bare account/address numbers, and vendor==subject, regardless of
        # what the classifier decided upstream.
        if not is_valid_vendor(context.vendor, context.subject, context.body):
            reason = f"Rejected implausible vendor '{context.vendor}' (likely misclassification)"
            context.mark_skip(reason)
            context.mark_read()
            # Surface the reject for a human glance rather than only a
            # silent skip - a guardrail can itself be wrong (e.g. reject a
            # legitimate but unusually-formatted vendor name), and this is
            # exactly the kind of case worth a quick confirm/override.
            if should_flag_for_review(context.item, guardrail_failed=True):
                account_email = getattr(context.gmail_agent, "email", "")
                ReviewQueue.enqueue(context.item, account_email=account_email, reason=f"guardrail: {reason}", body=context.body)
            return False

        # Trade Confirmation Guardrail — a stock/security buy or sell can have
        # a completely legitimate-looking vendor (the security name) and a
        # real dollar amount, so neither check above catches it. Only the
        # language itself ("Status change of a transaction (Sell)", etc.)
        # gives it away. Securities transactions are never a consumer
        # purchase, per categories.yaml.
        if _is_trade_confirmation(context.subject, context.body, context.description):
            context.mark_skip(f"Rejected: '{context.vendor}' looks like a securities trade confirmation, not a purchase")
            context.mark_read()
            return False

        if _is_incoming_funds_notice(context.subject, context.body, context.description):
            context.mark_skip(f"Rejected: '{context.vendor}' looks like an incoming-funds notice (deposit/credit), not a purchase")
            context.mark_read()
            return False

        # Bank/Merchant Deduplication Guardrail
        receipts_dir = Path(context.settings.receipts_dir)
        try:
            # context.date was already resolved by _resolve_transaction_date()
            # above (never empty, never future, always 'YYYY-MM-DD') - this
            # try/except is just a defensive backstop and shouldn't trigger.
            date_str = datetime.strptime(context.date[:10], '%Y-%m-%d').strftime('%Y%m%d')
        except:
            date_str = datetime.now().strftime('%Y%m%d')

        if receipts_dir.exists():
            for existing_file in receipts_dir.glob(f"{date_str}_*.json"):
                try:
                    with open(existing_file, 'r', encoding='utf-8') as ef:
                        existing_data = json.load(ef)
                        if abs(existing_data.get("amount", 0.0) - context.amount) < 0.01:
                            logger.info(f"⏭️ Skipping duplicate alert: ${context.amount:.2f} already captured via {existing_file.name}")
                            context.mark_read()
                            
                            from .processed_tracker import get_processed_tracker
                            get_processed_tracker().mark_processed(context.email_id)
                            return False
                except Exception as e:
                    logger.debug(f"Error checking deduplication file {existing_file}: {e}")

        if context.amount <= 0:
            context.mark_skip("Validation failed: No valid transaction amount discovered.")
            context.mark_read()
            return False

        return self._generate_receipt(context)

    def _generate_receipt(self, context: TransactionContext) -> bool:
        if context.amount <= 0:
            context.mark_skip(f"No amount found (amount={context.amount})")
            context.mark_read()
            return False
        
        receipts_dir = Path(context.settings.receipts_dir)
        receipts_dir.mkdir(parents=True, exist_ok=True)
        
        clean_vendor = re.sub(r'[^A-Za-z0-9]', '_', str(context.vendor))[:30]
        clean_vendor = re.sub(r'_+', '_', clean_vendor).strip('_') or "Unknown"
        
        try:
            # Same as above: context.date is already a resolved, safe
            # 'YYYY-MM-DD' string by this point - defensive backstop only.
            date_obj = datetime.strptime(context.date[:10], '%Y-%m-%d')
            date_str = date_obj.strftime('%Y%m%d')
        except (ValueError, TypeError):
            date_str = datetime.now().strftime('%Y%m%d')
        
        card_suffix = context.card if context.card != '0000' else '****'
        receipt_number = f"GEN{date_str}-{card_suffix}-{int(context.amount * 100):03d}"
        
        filename = f"{date_str}_{clean_vendor}.json"
        filename = re.sub(r'_{2,}', '_', filename)
        filepath = receipts_dir / filename
        
        counter = 1
        while filepath.exists():
            filename = f"{date_str}_{clean_vendor}_{counter}.json"
            filepath = receipts_dir / filename
            counter += 1
        
        receipt_data = {
            "receiptNumber": receipt_number,
            "type": "PURCHASE",
            "vendor": context.vendor,
            "date": context.date[:10] if context.date else datetime.now().strftime('%Y-%m-%d'),
            "amount": round(context.amount, 2),
            "card": f"****{context.card}" if context.card != '0000' else "____",
            "description": context.description if context.description else None,
            "metadata": {
                "extractionMethod": "LLM",
                "generated": datetime.now().isoformat() + "Z",
                "originalEmail": context.subject if context.subject else "Unknown",
                "emailId": context.email_id
            }
        }
        
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(receipt_data, f, indent=2, ensure_ascii=False)
        
        context.receipt_path = str(filepath)
        
        from .processed_tracker import get_processed_tracker
        tracker = get_processed_tracker()
        tracker.mark_processed(context.email_id)
        
        logger.info(f"✅ Generated receipt: {filename} (${context.amount:.2f}) - #: {receipt_number}")
        context.mark_read()

        if context.date_used_fallback and should_flag_for_review(context.item, guardrail_failed=True):
            account_email = getattr(context.gmail_agent, "email", "")
            ReviewQueue.enqueue(
                context.item,
                account_email=account_email,
                reason=f"date fallback used - resolved to {context.date} from the email's received date, not an extracted transaction date",
                body=context.body,
            )

        return True


# ============================================================================
# Main Processor
# ============================================================================

class TransactionProcessor:
    """Process email transactions - only FINANCE_TRANSACTION generates receipts."""
    
    def __init__(self, gmail_agent, settings, llm_client):
        self.gmail_agent = gmail_agent
        self.settings = settings
        self.llm_client = llm_client
    
    def process_item(self, item: Dict) -> Optional[Dict]:
        context = TransactionContext(item, self.gmail_agent, self.settings, self.llm_client)
        
        logger.info(f"📊 Processing: category={context.category}, action={context.action}")
        
        if context.category == "FINANCE_TRANSACTION" and context.action == "generate":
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
                        "type": "PURCHASE"
                    }
        
        # Only items the classifier actually meant to read/generate may be marked
        # read here - an explicit KEEP must never fall through to mark-read.
        if (context.email_id and context.email_id != "unknown"
                and str(context.action).lower() in ("generate", "read")):
            if mark_email_read(self.gmail_agent.service, context.email_id, msg=item.get("msg"), item=item):
                logger.info(f"📧 Marked email {context.email_id[:10]}... as read")
        else:
            logger.info(f"⏭️ Skipping: {context.category} → READ (no expense)")
        
        return None


# ============================================================================
# Node Factory
# ============================================================================

def create_generate_node(settings, gmail_agent, llm_client):
    """Create node that generates receipts only for FINANCE_TRANSACTION."""
    
    def generate_receipts(state: GmailState) -> Dict:
        logger.info("gmail.generate › generating receipts from bank transactions")
        
        processor = TransactionProcessor(gmail_agent, settings, llm_client)
        
        generated = []
        paths = list(state.get("receipt_paths", []))
        
        for item in state.get("classified", []):
            try:
                result = processor.process_item(item)
                if result:
                    generated.append(result)
                    paths.append(result["path"])
            except Exception as e:
                logger.error(f"Error processing item: {e}", exc_info=True)
        
        return {"generated_receipts": generated, "receipt_paths": paths}
    
    return generate_receipts