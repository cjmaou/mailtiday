# gmail/classify.py - LLM only classifies, code decides action

import json
import logging
import re
import os
from typing import Dict, Optional

from .state import GmailState
from .helpers import (
    get_header, get_email_body, has_attachment,
    parse_json_response,
    _normalize_table_body,
    extract_vendor_from_description,
    extract_vendor_from_text,
    extract_amount_from_text,
    mask_sender,
    mask_email,
    sanitize_for_logs,
)
from .preprocessor import preprocess_email
from .prompt_secure import get_prompt_cache
from .cache_pattern import get_pattern_cache
from .cache_sender import SenderCache
from gmail.prompt_manager import get_prompt_manager
from gmail.category_config import get_category_config
from .prompt_learner import get_prompt_learner
from learning.graph_integration import check_user_rules

logger = logging.getLogger(__name__)


# ─── SENDER DISPLAY-NAME FALLBACK ──────────────────────────────────────────

_TWO_PART_TLDS = {
    "co.uk", "com.au", "co.jp", "co.nz", "co.in", "com.br",
    "co.za", "org.uk", "ac.uk", "com.mx", "co.kr",
}
_NOISE_SUBDOMAINS = {
    "mail", "www", "smtp", "email", "notifications", "notify",
    "no-reply", "noreply", "em", "e", "mx", "alerts",
}


def _derive_sender_from_domain(sender: str, raw_sender: str) -> str:
    """If the preprocessed sender is empty or an 'unknown' placeholder, derive
    a readable display name from the sending domain instead (e.g.
    'noreply@amazon.com' -> 'Amazon', 'alerts@mail.chase.co.uk' -> 'Chase').
    Falls back to whatever we have if no domain can be extracted."""
    candidate = (sender or "").strip()
    if candidate and candidate.lower() not in ("unknown", "unknown sender", "none"):
        return candidate

    for source in (raw_sender, candidate):
        if not source:
            continue
        match = re.search(r'@([\w.-]+)', source)
        if not match:
            continue
        domain = match.group(1).lower()
        parts = [p for p in domain.split(".") if p]

        # Strip leading noise subdomains (mail., www., notifications., etc.)
        while len(parts) > 2 and parts[0] in _NOISE_SUBDOMAINS:
            parts = parts[1:]

        if len(parts) >= 3 and ".".join(parts[-2:]) in _TWO_PART_TLDS:
            label = parts[-3]
        elif len(parts) >= 2:
            label = parts[-2]
        else:
            label = parts[0]

        return label.replace("-", " ").title()

    return candidate or "Unknown Sender"


# ─── PROMPT BUILDING ──────────────────────────────────────────────────────

def _build_classification_prompt(sender: str, subject: str, body: str) -> str:
    """
    Build the classification prompt for LLM using PromptManager.
    """
    prompt_manager = get_prompt_manager()
    masked_sender = mask_sender(sender)
    logger.debug(f"📤 Sender: {masked_sender}")
    
    prompt_data = prompt_manager.compose_prompt(
        sender_email=sender,
        email_body=body,
        subject=subject
    )
    
    source = prompt_data.get('source', 'unknown')
    if source == 'bank':
        bank_name = prompt_data.get('bank_name', 'Unknown')
        template_id = prompt_data.get('template_id', '')
        logger.info(f"🏦 Using bank-specific prompt: {bank_name} (template: {template_id}) for {masked_sender}")
    else:
        logger.info(f"📝 Using fallback prompt for {masked_sender}")
    
    system_prompt = prompt_data.get('system', '')
    user_prompt = prompt_data.get('user', '')
    context_data = f"{user_prompt}\n\nFrom: {sender}\nSubject: {subject}\nBody: {body[:1500]}"
    
    return (
        f"<|im_start|>system\n{system_prompt}\nYou must respond with a single, valid JSON object and nothing else.<|im_end|>\n"
        f"<|im_start|>user\n{context_data}<|im_end|>\n"
        f"<|im_start|>assistant\n"
    )


# ─── HELPER FUNCTIONS ─────────────────────────────────────────────────────

def _create_amount_pattern(body: str, amount: float) -> str:
    amount_str = f"{amount:.2f}"
    if amount_str in body:
        idx = body.find(amount_str)
        context = body[max(0, idx - 40):min(len(body), idx + 40)]
        if "Purchase Amount:" in context:
            return r'Purchase Amount:\s*\$?(\d+\.\d{2})'
        elif "charged" in context.lower():
            return r'charged\s*\$?(\d+\.\d{2})'
        elif "Total:" in context:
            return r'Total:\s*\$?(\d+\.\d{2})'
        elif "purchase of" in context.lower():
            return r'purchase of\s*\$?(\d+\.\d{2})'
    return r'\$\s*(\d+\.\d{2})'


# Guard against boilerplate text elements masquerading as legitimate vendors
_INVALID_VENDOR_PHRASES = {
    "you have requested", "we have processed", "transaction confirmation", 
    "rbc royal bank", "royal bank", "credit card alert", "bank alert",
    "notification service", "dear customer", "account update"
}

# Structural patterns that are never a real merchant name, regardless of
# what category the LLM picked. These catch investment-alert leakage
# (bare tickers like "NVDA"/"QQQM"/"SGOV", option contracts like
# "NVDA 06/16/2028 115.00 C") and bare digit fragments (street/unit/account
# numbers like "3220" or "808509855") that get mistaken for a vendor.
_TICKER_LIKE_RE = re.compile(r'^[A-Z]{1,5}$')
_OPTION_CONTRACT_RE = re.compile(
    r'^[A-Z]{1,5}\s+\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4}\s+[\d.]+\s*[CP]?$', re.IGNORECASE
)
_DIGITS_ONLY_RE = re.compile(r'^[\d*xX#\s]+$')  # bare or masked account/card numbers, e.g. "3220", "********3220"
_MASK_ARTIFACT_RE = re.compile(r'[A-Z]{1,}x{2,}[A-Z]{1,}')  # e.g. "CHxxMR" — card-mask syntax leaking into vendor

# Common English function words. A "vendor" that's mostly made of these is
# almost certainly a stray sentence fragment pulled from body text (e.g.
# "it is how to avoid it"), not a business name.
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


# Brokerages/investment platforms never email consumer purchase receipts —
# see the FINANCE_TRANSACTION category rules in categories.yaml. This is a
# hard code-level backstop for that rule: these institutions have no
# bank-specific template (see prompt_manager.py) and every one of their
# emails routes through the shared fallback prompt, so any staleness or
# drift in that cached prompt bypasses the categories.yaml guidance
# entirely. A digit/structural check alone won't catch "Schwab" — it's a
# real word — so it needs its own explicit denylist.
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


# A trade confirmation can have a perfectly legitimate-looking vendor
# (the actual security name, e.g. "NVIDIA CORP CDR C$HDG") and a real
# dollar amount that genuinely appears in the email — so neither the
# structural vendor checks nor the amount-provenance check catch it. Only
# the language itself gives it away: this is a securities trade, not a
# consumer purchase, whether it's a buy or (as here) a sell.
_TRADE_CONFIRMATION_RE = re.compile(
    r'status change of a transaction|trade confirmation|order execution'
    r'|\(buy\)|\(sell\)|\(bought\)|\(sold\)|shares (bought|sold|executed)|settlement date'
    r'|action:\s*(bought|sold)|principal amount',
    re.IGNORECASE
)


def _is_trade_confirmation(*texts: str) -> bool:
    return any(_TRADE_CONFIRMATION_RE.search(t or '') for t in texts)


# Deposits/credits are money moving IN to the account — the opposite
# direction of a purchase — regardless of what vendor name (if any) is
# attached. Catches "Deposit Notice" style alerts even when a masked
# account number gets extracted as a plausible-looking vendor.
_INCOMING_FUNDS_RE = re.compile(
    r'deposit (notice|alert|confirmation)|funds (have been |were )?deposited'
    r'|account (has been |was )?credited|direct deposit|payment received',
    re.IGNORECASE
)


def _is_incoming_funds_notice(*texts: str) -> bool:
    return any(_INCOMING_FUNDS_RE.search(t or '') for t in texts)


def _appears_in_source(candidate: str, haystack: str) -> bool:
    """Loose provenance check, ignoring case/punctuation/whitespace differences:
    does a normalized version of `candidate` actually occur in `haystack`?
    Used to catch fields (vendor, amount, card) that got pulled in from a
    DIFFERENT email — e.g. a cached/learned template, a prior example, or a
    previously-processed email in the same run — rather than the one
    actually being classified right now."""
    norm_candidate = re.sub(r'[^A-Za-z0-9]', '', candidate or '').lower()
    norm_haystack = re.sub(r'[^A-Za-z0-9]', '', haystack or '').lower()
    if len(norm_candidate) < 3:
        return True  # too short to meaningfully check, don't false-flag
    return norm_candidate in norm_haystack


def _is_structurally_invalid_vendor(vendor: str, subject: str = "") -> bool:
    """Reject vendor strings that can never be a real merchant, independent
    of the boilerplate-phrase denylist above."""
    v = (vendor or "").strip()
    if not v:
        return True
    if _DIGITS_ONLY_RE.match(v):
        return True
    if _TICKER_LIKE_RE.match(v) or _OPTION_CONTRACT_RE.match(v):
        return True
    if _MASK_ARTIFACT_RE.search(v):
        return True
    if _looks_like_sentence_fragment(v):
        return True
    if _is_known_non_merchant_institution(v):
        return True
    if subject and v.lower() == subject.strip().lower():
        return True
    return False

def _create_vendor_pattern(body: str, vendor: str) -> str:
    if not vendor or vendor.lower().strip() in _INVALID_VENDOR_PHRASES:
        return r''
        
    if vendor in body:
        idx = body.find(vendor)
        context = body[max(0, idx - 50):min(len(body), idx + 30)]
        if "Transaction Description:" in context:
            return r'Transaction Description:\s*(.+?)(?:\n|$)'
        elif "Merchant:" in context:
            return r'Merchant:\s*(.+?)(?:\n|$)'
        elif "at " in context.lower():
            return r'at\s+([A-Z][A-Za-z0-9\-\& ]+?)(?:\s+on\s|\.|$)'
        elif "towards" in context.lower():
            return r'towards\s+(.+?)(?:\.|\n|$)'
    return r''


# ─── DATE / CARD LAST4 FALLBACK EXTRACTION ─────────────────────────────────

_MONTHS = (
    r"Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
    r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?"
)
_MONTH_TO_NUM = {
    "jan": "01", "feb": "02", "mar": "03", "apr": "04", "may": "05", "jun": "06",
    "jul": "07", "aug": "08", "sep": "09", "oct": "10", "nov": "11", "dec": "12",
}

_DATE_LABELED_RE = re.compile(
    r'(?:Transaction\s+Date|Posted\s+(?:on|date)|Date)\s*:?\s*'
    r'(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}/\d{1,2}/\d{2,4}|' + _MONTHS + r'\.?\s+\d{1,2},?\s+\d{4})',
    re.IGNORECASE,
)
_DATE_BARE_RE = re.compile(
    r'\b(\d{4}-\d{1,2}-\d{1,2})\b|\b(\d{1,2}/\d{1,2}/\d{2,4})\b|'
    r'\b(' + _MONTHS + r')\.?\s+(\d{1,2}),?\s+(\d{4})\b',
    re.IGNORECASE,
)
_CARD_LAST4_RE = re.compile(
    r'(?:card|account|acct)?\s*(?:ending\s+(?:in|with)|x{2,4}|\*{1,4}|#{1,4})\s*[\-\s]?(\d{4})\b'
    r'|\bx(\d{4})\b',
    re.IGNORECASE,
)


def _normalize_date(raw: str) -> str:
    """Best-effort conversion of a matched date string to YYYY-MM-DD."""
    raw = raw.strip().rstrip(",")
    m = re.match(r'^(\d{4})-(\d{1,2})-(\d{1,2})$', raw)
    if m:
        y, mo, d = m.groups()
        return f"{y}-{int(mo):02d}-{int(d):02d}"
    m = re.match(r'^(\d{1,2})/(\d{1,2})/(\d{2,4})$', raw)
    if m:
        mo, d, y = m.groups()
        y = f"20{y}" if len(y) == 2 else y
        return f"{y}-{int(mo):02d}-{int(d):02d}"
    m = re.match(r'^(' + _MONTHS + r')\.?\s+(\d{1,2}),?\s+(\d{4})$', raw, re.IGNORECASE)
    if m:
        mon, d, y = m.groups()
        mo = _MONTH_TO_NUM.get(mon[:3].lower(), "01")
        return f"{y}-{mo}-{int(d):02d}"
    return ""


def extract_date_from_text(body: str) -> str:
    """Find a transaction/posted date in the email body and normalize to YYYY-MM-DD."""
    if not body:
        return ""
    m = _DATE_LABELED_RE.search(body)
    if m:
        normalized = _normalize_date(m.group(1))
        if normalized:
            return normalized
    m = _DATE_BARE_RE.search(body)
    if m:
        matched = m.group(0)
        normalized = _normalize_date(matched)
        if normalized:
            return normalized
    return ""


def extract_card_last4_from_text(body: str) -> str:
    """Find the last 4 digits of a card/account number in the email body."""
    if not body:
        return ""
    m = _CARD_LAST4_RE.search(body)
    if m:
        return m.group(1) or m.group(2)
    return ""


def _is_learning_enabled() -> bool:
    return os.getenv('GMAIL_SELF_LEARN', 'true').lower() == 'true'


def _get_max_learn_patterns() -> int:
    try:
        return int(os.getenv('GMAIL_MAX_LEARN_PATTERNS', '1000'))
    except ValueError:
        return 1000


# ─── NODE FACTORY ──────────────────────────────────────────────────────────

_structured_cache = get_pattern_cache()
_sender_cache = SenderCache()

def create_classify_node(llm_client):
    """Create the classification node for the Gmail processing graph."""

    def classify_email(state: GmailState) -> Dict:
        logger.info("gmail.classify › classifying emails")
        classified = []
        errors = []
        
        prompt_manager = get_prompt_manager()
        config = get_category_config()
        learner = get_prompt_learner()

        for msg in state.get("raw_messages", []):
            try:
                raw_sender = get_header(msg, "From")
                raw_subject = get_header(msg, "Subject")
                raw_body = get_email_body(msg, 2000)
                has_att = has_attachment(msg)

                email_data = preprocess_email(
                    msg=msg,
                    raw_subject=raw_subject,
                    raw_sender=raw_sender,
                    raw_body=_normalize_table_body(raw_body),
                )

                sender = email_data["sender"]
                sender = _derive_sender_from_domain(sender, raw_sender)
                subject = email_data["subject"]
                body = email_data["body"]
                is_fwd = email_data["is_forwarded"]
                masked_sender = mask_sender(sender)

                # User Rules (Instant hit)
                user_hit = check_user_rules(sender, subject, body)
                if user_hit:
                    primary_category = user_hit["category"]
                    action = user_hit["action"].lower()
                    requires_action = prompt_manager.get_requires_action(primary_category)

                    amount, vendor, date, card_last4, description = 0.0, "", "", "0000", ""
                    if primary_category == "FINANCE_TRANSACTION" and action == "generate":
                        amount = extract_amount_from_text(body)
                        vendor = extract_vendor_from_description(body) or extract_vendor_from_text(body)
                        date = extract_date_from_text(body)
                        card_last4 = extract_card_last4_from_text(body) or "0000"
                        description = f"{vendor} — {subject}" if vendor else subject

                        if _is_structurally_invalid_vendor(vendor, subject):
                            logger.warning(
                                f"⚠️ User-rule hit produced implausible vendor '{vendor}' "
                                f"(ticker/account-number/subject-echo). Downgrading to read, no receipt."
                            )
                            action = "read"
                            amount = 0.0

                    classified.append({
                        "id": msg["id"], "msg": msg, "has_attachment": has_att, "is_forwarded": is_fwd,
                        "sender": sender, "subject": subject,
                        "importance": "important" if action in ("keep", "generate") else False,
                        "category": primary_category.lower(), "primary_category": primary_category,
                        "subcategory": "", "action": action, "vendor": vendor, "amount": amount,
                        "date": date, "card_last4": card_last4, "description": description,
                        "requires_action": requires_action, "priority": "medium",
                        "reason": f"user_rule_hit ({user_hit['confidence']})",
                    })
                    continue

                # Pattern Cache Lookups (Ignore if cached vendor is flagged as an invalid phrase)
                pattern, extraction = _structured_cache.get(sender, subject, body)
                if (pattern and extraction.success and extraction.amount > 0
                        and extraction.vendor.lower().strip() not in _INVALID_VENDOR_PHRASES
                        and not _is_structurally_invalid_vendor(extraction.vendor, subject)):
                    classified.append({
                        "id": msg["id"], "msg": msg, "has_attachment": has_att, "is_forwarded": is_fwd,
                        "sender": sender, "subject": subject,
                        "importance": "important", "category": "bank_transaction", "primary_category": "FINANCE_TRANSACTION",
                        "subcategory": "banking", "action": "generate", "vendor": extraction.vendor, "amount": extraction.amount,
                        "date": extraction.date, "card_last4": extraction.card_last4,
                        "description": f"{extraction.vendor} ${extraction.amount:.2f}" if extraction.vendor else f"${extraction.amount:.2f}",
                        "requires_action": True, "priority": "medium", "reason": "structured_pattern_hit",
                    })
                    continue

                # LLM execution fallback
                prompt = _build_classification_prompt(sender, subject, body)
                response = llm_client.generate(prompt)
                
                if isinstance(response, str):
                    if response.strip().startswith("```json"):
                        response = response.split("```json")[-1].split("```")[0].strip()
                    elif response.strip().startswith("```"):
                        response = response.split("```")[1].split("```")[0].strip()
                
                logger.info(f"llm response: {response}")
                
                if isinstance(response, dict):
                    data = response
                else:
                    data = parse_json_response(response)
                    
                primary_category = str(data.get("category") or data.get("primary_category") or "OTHER").strip().upper()
                confidence = data.get("confidence", 0.5)
                llm_reason = data.get("reason", "")
                
                # 🛡️ EXPLICIT CLEAN STATE CLEARANCE: Prevent cross-leakage from any previous loop execution 
                amount = 0.0
                vendor = ""
                date = ""
                card_last4 = "0000"
                description = ""

                if primary_category == "FINANCE_TRANSACTION":
                    try:
                        amount = float(data.get("amount", 0) or 0)
                    except (ValueError, TypeError):
                        amount = 0.0
                        
                    vendor = str(data.get("vendor", "") or "").strip()
                    date = str(data.get("date", "") or "").strip()
                    card_last4 = str(data.get("card_last4", "") or "0000").strip()

                    # Intercept and correct masked card sequence placeholders or zeroes
                    if not card_last4 or card_last4 == "0000" or "*" in card_last4 or "x" in card_last4.lower():
                        logger.warning(f"⚠️ LLM returned generic masked card sequence '{card_last4}'. Executing programmatic regex lookup.")
                        card_last4 = extract_card_last4_from_text(body) or "0000"
                    elif card_last4 not in body and card_last4 not in subject:
                        # The LLM returned a confident, well-formed 4-digit answer, but those
                        # exact digits don't appear anywhere in the source email. This is how
                        # digits from the prompt's own few-shot examples (e.g. "0698") get
                        # echoed into unrelated emails instead of the "return 0000" instruction
                        # being followed. Never trust a card number we can't verify against the
                        # actual email text.
                        logger.warning(
                            f"⚠️ LLM returned card '{card_last4}' that does not appear in the email body/subject "
                            f"— likely hallucinated from a prompt example. Discarding."
                        )
                        card_last4 = extract_card_last4_from_text(body) or "0000"

                    # Intercept invalid systemic boilerplate elements from vendor field
                    if (not vendor or vendor.lower().strip() in _INVALID_VENDOR_PHRASES
                            or _is_structurally_invalid_vendor(vendor, subject)):
                        logger.warning(f"⚠️ LLM extracted invalid boilerplate vendor '{vendor}'. Forcing pattern extraction.")
                        vendor = extract_vendor_from_description(body) or extract_vendor_from_text(body) or ""

                    if amount <= 0:
                        amount = extract_amount_from_text(body)
                    if not date:
                        date = extract_date_from_text(body)

                    # Rhetorical Marketing Hook Check — "Would $3,000 a month
                    # work for you?" style phrasing is a sales pitch, not a
                    # charge, even though the dollar figure genuinely appears
                    # in the text (so the provenance check below won't catch
                    # it). Look for a hook phrase within ~60 chars of the
                    # amount, or the amount's sentence ending in "?".
                    if amount > 0:
                        haystack = f"{subject}. {body}"
                        amt_str = f"{amount:,.0f}"
                        idx = haystack.find(f"${amt_str}")
                        if idx == -1:
                            idx = haystack.find(amt_str)
                        if idx != -1:
                            window = haystack[max(0, idx - 60):idx + 60].lower()
                            hook_phrases = ("would ", "what if", "could you", "imagine ",
                                            "what would you do with", "work for you")
                            if "?" in window or any(h in window for h in hook_phrases):
                                logger.warning(
                                    f"⚠️ Amount {amount} appears inside rhetorical/marketing phrasing "
                                    f"('{haystack[max(0,idx-30):idx+30]}...') — not a real charge. Discarding."
                                )
                                amount = 0.0

                    # Amount Provenance Check — a real charge amount should be
                    # findable, in some numeric form, in the actual email. If
                    # the LLM's amount doesn't appear anywhere (accounting for
                    # comma/currency formatting), it's likely fabricated
                    # outright rather than an actual charge.
                    if amount > 0:
                        haystack = f"{subject} {body}"
                        amount_variants = {
                            f"{amount:.2f}", f"{amount:,.2f}", f"{amount:.0f}", f"{amount:,.0f}"
                        }
                        if not any(v in haystack for v in amount_variants):
                            logger.warning(
                                f"⚠️ Amount {amount} does not appear (in any formatting) in the source email "
                                f"— likely fabricated, not a real charge. Discarding."
                            )
                            amount = 0.0

                    description = f"{vendor} — {subject}" if vendor else subject

                    # Final gate: even after fallback extraction, a vendor that's
                    # a bare ticker, option contract, digit string, or an echo of
                    # the subject line is never a real merchant. This is the
                    # root-cause fix for investment/statement emails (NVDA,
                    # QQQM, SGOV, index funds, address/account numbers like
                    # "3220") getting misclassified into purchase receipts.
                    #
                    # It's also gated on provenance: a vendor that doesn't
                    # trace back to this email's own text at all is a sign of
                    # cross-email contamination (a cached template, a prompt
                    # example, or a different email's data attaching itself
                    # here) — e.g. "20 20 BLIND INSTALLATI" showing up on an
                    # unrelated TD Bank ACH alert that never mentions it.
                    source_text = f"{subject} {body}"
                    if (_is_structurally_invalid_vendor(vendor, subject)
                            or not _appears_in_source(vendor, source_text)
                            or _is_trade_confirmation(subject, body, description)
                            or _is_incoming_funds_notice(subject, body, description)):
                        logger.warning(
                            f"⚠️ Vendor '{vendor}' is implausible, does not trace back to this email's text, "
                            f"is a securities trade confirmation, or is an incoming-funds notice (deposit/credit) "
                            f"— none of these are a purchase. Treating '{primary_category}' classification "
                            f"as unreliable; forcing no-receipt."
                        )
                        amount = 0.0

                action = prompt_manager.get_default_action(primary_category).upper()
                requires_action = prompt_manager.get_requires_action(primary_category)
                
                if action == 'KEEP' and primary_category == 'FINANCE_TRANSACTION' and amount > 0:
                    action = 'GENERATE'
                    requires_action = False
                
                if action == "DELETE":
                    action = "READ"

                is_important = action in ("KEEP", "GENERATE")
                logger.info(f"📧 {msg['id'][:10]}… → {primary_category} → {action.lower()} (conf: {confidence:.2f}) for {masked_sender}")

                # Structured pattern-learning triggers (Strict filtering against boilerplate vendors)
                if _is_learning_enabled() and amount > 0 and vendor and vendor.lower().strip() not in _INVALID_VENDOR_PHRASES:
                    if primary_category == "FINANCE_TRANSACTION" or action == "GENERATE":
                        logger.info(f"🔮 Bypassing pattern.json creation for {sender} (Forcing pure LLM pipeline).")
                    else:
                        stats = _structured_cache.get_stats()
                        if stats.get('total_patterns', 0) < _get_max_learn_patterns():
                            _structured_cache.learn_pattern(
                                sender=sender, subject=subject, body=body,
                                amount_pattern=_create_amount_pattern(body, amount),
                                vendor_pattern=_create_vendor_pattern(body, vendor),
                            )

                # Prompt self-learning trigger
                if primary_category and action:
                    try:
                        learner.learn_from_email(
                            sender=sender,
                            category=primary_category,
                            action=action,
                            amount=amount,
                            vendor=vendor,
                            date=date,
                            subject=subject,
                            body=body
                        )
                    except Exception as learn_err:
                        logger.warning(f"Self-learning failed completely: {learn_err}")

                classified.append({
                    "id": msg["id"], "msg": msg, "has_attachment": has_att, "is_forwarded": is_fwd,
                    "sender": sender, "subject": subject,
                    "importance": "important" if is_important else False, "category": primary_category.lower(),
                    "primary_category": primary_category, "subcategory": "", "action": action.lower(),
                    "vendor": vendor, "amount": amount, "date": date, "card_last4": card_last4,
                    "description": description, "requires_action": requires_action, "priority": "medium",
                    "reason": f"llm: {llm_reason} (conf: {confidence:.2f})",
                })

            except Exception as e:
                logger.error(f"Classify error {msg.get('id','?')[:10]}: {e}", exc_info=True)
                errors.append(str(e))
                try:
                    fallback_sender = get_header(msg, "From")
                except Exception:
                    fallback_sender = ""
                fallback_sender = _derive_sender_from_domain(fallback_sender, fallback_sender)
                try:
                    fallback_subject = get_header(msg, "Subject")
                except Exception:
                    fallback_subject = ""
                classified.append({
                    "id": msg.get("id", ""), "msg": msg, "has_attachment": False, "is_forwarded": False,
                    "sender": fallback_sender, "subject": fallback_subject,
                    "importance": "important", "category": "other", "primary_category": "OTHER",
                    "subcategory": "", "action": "keep", "vendor": "", "amount": 0, "date": "",
                    "card_last4": "0000", "description": "", "requires_action": True, "priority": "low",
                    "reason": f"error: {e}",
                })

        pm_stats = prompt_manager.get_stats()
        logger.info(f"📊 PromptManager: {pm_stats['lookup_size']} domains mapped, {pm_stats['template_cache_size']} templates")
        stats = _structured_cache.get_stats()
        logger.info(f"📊 Cache: {stats.get('total_patterns', 0)} patterns")
        learner_stats = learner.get_stats()
        logger.info(f"📚 Self-Learning: {learner_stats.get('total_domains', 0)} domains, {learner_stats.get('total_emails_learned', 0)} emails")
        
        return {"classified": classified, "errors": errors}

    return classify_email