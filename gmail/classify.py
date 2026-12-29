from __future__ import annotations
# gmail/classify.py - rules, ML, and LLM classify; code decides action

import json
import logging
import math
import re
import os
from pathlib import Path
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
from gmail.prompt_manager import get_prompt_manager, RECEIPT_EXTRACTION_POLICY
from gmail.category_config import get_category_config
from .prompt_learner import get_prompt_learner
from learning.graph_integration import check_user_rules
from .safety import (coerce_confidence, enforce_read_policy, evaluate_read, government_sender_reason,
                     dmarc_failure_reason, sender_protection_reason, subject_protection_reason)
from .promo_guard import promo_reason
from .classification_guard import corrected_category, municipal_collection_reason
from .category_normalizer import normalize_category
from utils.prompt_guard import escape_model_tokens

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

def _build_classification_prompt(sender: str, subject: str, body: str, category: str = None) -> str:
    """
    Build classification, or receipt extraction when a known category is supplied.
    """
    prompt_manager = get_prompt_manager()
    masked_sender = mask_sender(sender)
    logger.debug(f"📤 Sender: {masked_sender}")
    
    prompt_data = prompt_manager.compose_prompt(
        sender_email=sender,
        email_body=body,
        subject=subject,
        category=category,
    )
    
    source = prompt_data.get('source', 'unknown')
    if source == 'bank':
        bank_name = prompt_data.get('bank_name', 'Unknown')
        template_id = prompt_data.get('template_id', '')
        logger.debug(f"🏦 Using bank-specific prompt: {bank_name} (template: {template_id}) for {masked_sender}")
    elif category is None:
        logger.debug("Using classification prompt for %s", masked_sender)
    else:
        logger.debug("Using generic receipt extraction prompt for %s", masked_sender)
    
    if category is None:
        system_prompt = prompt_data.get('system', '')
        user_prompt = prompt_data.get('user', '')
    else:
        system_prompt = (
            prompt_data.get('system', '') + "\n\n"
            if source == "bank" else ""
        ) + RECEIPT_EXTRACTION_POLICY
        user_prompt = "Extract receipt fields from the current email only."
    context_data = escape_model_tokens(
        f"{user_prompt}\n\nFrom: {sender}\nSubject: {subject}\nBody: {body[:1500]}"
    )
    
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


def _load_public_classifier():
    """Load the embedding classifier first; retain lexical-model and LLM fallback."""
    model_dir = Path(__file__).parent
    embedding_path = model_dir / "email_embedding_model.json"
    legacy_path = model_dir / "email_classifier_model.json"

    if embedding_path.is_file():
        try:
            from .embed_model import EmbeddingClassifier
            classifier = EmbeddingClassifier.load(embedding_path)
        except Exception as exc:
            logger.warning(
                "Cannot load embedding classifier %s (%s); trying the legacy public model",
                embedding_path, type(exc).__name__,
            )
        else:
            logger.debug("Embedding classifier loaded from %s", embedding_path)
            return classifier

    if legacy_path.is_file():
        try:
            from .public_model import PublicClassifier
            classifier = PublicClassifier.load(legacy_path)
        except Exception as exc:
            logger.warning(
                "Cannot load legacy public classifier %s (%s); continuing without it",
                legacy_path, type(exc).__name__,
            )
            return None
        logger.debug("Legacy public classifier loaded from %s", legacy_path)
        return classifier

    logger.debug("Public classifier model not found; continuing with rules and LLM")
    return None


def create_classify_node(llm_client):
    """Create the classification node for the Gmail processing graph."""
    # Empty keeps ML in shadow mode. Populate with app category names to enable
    # one or more vetted categories; GENERATE/expense categories remain excluded.
    ml_decides = {
        category.strip().upper()
        for category in os.getenv("GMAIL_ML_CATEGORIES", "").split(",")
        if category.strip()
    }
    public_classifier = _load_public_classifier()

    def classify_email(state: GmailState) -> Dict:
        logger.debug("gmail.classify › classifying emails")
        classified = []
        errors = []
        routing = {"messages": 0, "rules": 0, "ml": 0, "ml_shadow": 0, "llm_classification": 0,
                   "llm_extraction": 0, "llm_messages": 0}
        
        prompt_manager = get_prompt_manager()
        config = get_category_config()
        learner = get_prompt_learner()
        from .ml_classifier import MLClassificationEngine
        ml_engine = MLClassificationEngine(ml_decides, public_classifier=public_classifier)

        raw_messages = state.get("raw_messages", [])
        if not raw_messages:
            logger.debug("ML trace: called=no reason=no_messages_reached_classifier")
        for msg in raw_messages:
            primary_category = "NEEDS_REVIEW"
            confidence = 0.0
            routing["messages"] += 1
            used_llm = False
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

                # Municipal collection notices must not inherit an old sender-wide finance rule.
                municipal_reason = municipal_collection_reason(raw_sender, subject, body)
                if municipal_reason:
                    logger.debug("ML trace: id=%s called=no reason=municipal_rule", str(msg.get("id", "?"))[-10:])
                    routing["rules"] += 1
                    classified.append({
                        "id": msg["id"], "msg": msg, "has_attachment": has_att, "is_forwarded": is_fwd,
                        "sender": sender, "subject": subject, "importance": "important",
                        "category": "government", "primary_category": "GOVERNMENT", "subcategory": "",
                        "action": "keep", "vendor": "", "amount": 0.0, "date": "", "card_last4": "0000",
                        "description": "", "requires_action": True, "priority": "medium",
                        "reason": municipal_reason, "confidence": 1.0, "classification_source": "rule",
                    })
                    continue

                # User Rules (Instant hit). Explicit authentication failure invalidates
                # sender/domain trust and prevents forged mail bypassing the LLM.
                dmarc_reason = dmarc_failure_reason(msg)
                user_hit = None if dmarc_reason else check_user_rules(sender, subject, body, raw_sender=raw_sender)
                if dmarc_reason:
                    logger.warning("Refusing user-rule match for explicit DMARC failure: id=%s", str(msg["id"])[-10:])
                if user_hit:
                    logger.debug("ML trace: id=%s called=no reason=user_rule", str(msg.get("id", "?"))[-10:])
                    routing["rules"] += 1
                    primary_category, _how = normalize_category(user_hit["category"], config)
                    action = (config.get_forced_action(primary_category) or user_hit["action"]).lower()
                    # A learned action from an older policy must not suppress the
                    # current purchase workflow; the generation gate still applies.
                    if config.get_default_action(primary_category) == "GENERATE":
                        action = "generate"
                    try:
                        requires_action = prompt_manager.get_requires_action(primary_category)
                    except Exception:
                        requires_action = True  # category unknown to the config: assume it needs attention

                    amount, vendor, date, card_last4, description = 0.0, "", "", "0000", ""
                    if primary_category in config.get_generate_categories() and action == "generate":
                        amount = extract_amount_from_text(body)
                        vendor = extract_vendor_from_description(body) or extract_vendor_from_text(body)
                        date = extract_date_from_text(body)
                        card_last4 = extract_card_last4_from_text(body) or "0000"
                        description = f"{vendor} — {subject}" if vendor else subject

                    _confidence_raw = user_hit.get("confidence")
                    # 🐛 GUARD: user_hit comes from learning.graph_integration.
                    # check_user_rules(), a wrapper this codebase doesn't
                    # currently have visibility into. The underlying
                    # UserRuleStore.RuleMatch.confidence field is actually a
                    # STRING match-type label ("exact_sender"/"sender_domain"/
                    # "keyword"), not a numeric 0-1 score like the LLM path
                    # produces - it's unverified whether check_user_rules()
                    # converts that before returning it here. Coerce
                    # defensively rather than propagate a string into a
                    # field downstream code (review_queue.py) numerically
                    # thresholds - and default to full trust (1.0) since a
                    # user-taught rule is authoritative regardless of which
                    # match tier fired.
                    _confidence_value = _confidence_raw if isinstance(_confidence_raw, (int, float)) else 1.0
                    classified.append({
                        "id": msg["id"], "msg": msg, "has_attachment": has_att, "is_forwarded": is_fwd,
                        "sender": sender, "subject": subject,
                        "importance": "important" if action in ("keep", "generate") else False,
                        "category": primary_category.lower(), "primary_category": primary_category,
                        "subcategory": "", "action": action, "vendor": vendor, "amount": amount,
                        "date": date, "card_last4": card_last4, "description": description,
                        "requires_action": requires_action, "priority": "medium",
                        "reason": f"user_rule_hit ({user_hit['confidence']})",
                        "classification_source": "rule",
                        # 🐛 FIX: confidence was previously only embedded inside the
                        # free-text `reason` string above (in a different format per
                        # code path), so nothing downstream could reliably read it.
                        # Exposed as its own field so a review-queue/triage layer can
                        # threshold on it consistently across all three code paths.
                        "confidence": _confidence_value,
                    })
                    continue

                # Government senders (health.alberta.ca, gov.ab.ca, *.gov, gc.ca ...): classified
                # deterministically by domain - no LLM call (saves 10-60s each), nothing for the
                # prompt learner to mis-learn, and always kept unread. User rules above still win.
                gov_reason = government_sender_reason(raw_sender)
                if gov_reason:
                    logger.debug("ML trace: id=%s called=no reason=government_rule", str(msg.get("id", "?"))[-10:])
                    routing["rules"] += 1
                    logger.debug(f"🏛️ Government sender ({gov_reason}) → GOVERNMENT/keep for {masked_sender}")
                    classified.append({
                        "id": msg["id"], "msg": msg, "has_attachment": has_att, "is_forwarded": is_fwd,
                        "sender": sender, "subject": subject,
                        "importance": "important", "category": "government", "primary_category": "GOVERNMENT",
                        "subcategory": "", "action": "keep", "vendor": "", "amount": 0.0,
                        "date": "", "card_last4": "0000", "description": "",
                        "requires_action": True, "priority": "medium",
                        "reason": f"government_domain ({gov_reason})",
                        "classification_source": "rule",
                        "confidence": 1.0,
                    })
                    continue

                # Shadow-evaluate confirmed examples before the LLM, except for
                # failed authentication or independently protected mail. The guess
                # is logged for evaluation; only explicitly enabled, non-expense
                # categories may bypass the LLM classifier.
                protected = (sender_protection_reason(raw_sender) or sender_protection_reason(sender)
                             or subject_protection_reason(subject))
                ml_decision = ml_engine.evaluate(
                    message_id=msg.get("id", "?"), raw_sender=raw_sender, subject=subject,
                    body=body, dmarc_failed=bool(dmarc_reason),
                    protection_reason=protected, valid_categories=set(config.get_categories()),
                    generate_categories=set(config.get_generate_categories()),
                )
                if ml_decision:
                    ml_category = ml_decision.category
                    routing["ml_shadow"] += 1

                if ml_decision and ml_decision.mode == "active":
                    source = "ml"
                    routing["ml"] += 1
                    data = {
                        "category": ml_decision.category, "confidence": ml_decision.confidence,
                        "reason": f"prediction from {ml_decision.source} ML model",
                    }
                else:
                    source = "llm"
                    routing["llm_classification"] += 1
                    routing["llm_messages"] += 1
                    used_llm = True
                    prompt = _build_classification_prompt(sender, subject, body)
                    response = llm_client.generate(prompt)

                    if isinstance(response, str):
                        if response.strip().startswith("```json"):
                            response = response.split("```json")[-1].split("```")[0].strip()
                        elif response.strip().startswith("```"):
                            response = response.split("```")[1].split("```")[0].strip()

                    logger.debug("Classification response received (%d characters).", len(str(response)))
                    data = response if isinstance(response, dict) else parse_json_response(response)
                    
                primary_category = str(data.get("category") or data.get("primary_category") or "NEEDS_REVIEW").strip().upper()
                # The LLM sometimes invents category names ("Transaction Alert"); an unknown name silently
                # becomes action=keep, skips receipt extraction and gets learned. Map it to a real category.
                _llm_category = primary_category
                primary_category, _how = normalize_category(primary_category, config)
                if primary_category != _llm_category:
                    logger.warning(f"↪️ LLM category {_llm_category!r} is not in the category list → "
                                   f"{primary_category} ({_how})")
                _conf = coerce_confidence(data.get("confidence"))
                confidence = _conf if _conf is not None else 0.5
                llm_reason = data.get("reason", "")
                primary_category, correction = corrected_category(msg, raw_sender, subject, body, primary_category)
                if correction:
                    llm_reason = f"{llm_reason} | classification guard: {correction}"
                    logger.debug("Classification guard corrected category to %s: %s", primary_category, correction)
                
                # 🛡️ EXPLICIT CLEAN STATE CLEARANCE: Prevent cross-leakage from any previous loop execution 
                amount = 0.0
                vendor = ""
                date = ""
                card_last4 = "0000"
                description = ""
                policy_note = ""

                if primary_category in config.get_generate_categories():
                    routing["llm_extraction"] += 1
                    if not used_llm:
                        routing["llm_messages"] += 1
                        used_llm = True
                    response = llm_client.generate(
                        _build_classification_prompt(sender, subject, body, primary_category)
                    )
                    receipt_data = response if isinstance(response, dict) else parse_json_response(response)
                    if not isinstance(receipt_data, dict) or not {
                        "amount", "vendor", "date", "card_last4"
                    } <= receipt_data.keys():
                        raise ValueError("Receipt extraction did not return the required receipt fields")
                    try:
                        amount = float(receipt_data.get("amount", 0) or 0)
                    except (ValueError, TypeError):
                        raise ValueError("Receipt extraction returned an invalid amount")
                    if not math.isfinite(amount) or amount < 0:
                        raise ValueError("Receipt extraction amount must be finite and nonnegative")
                        
                    vendor = str(receipt_data.get("vendor", "") or "").strip()
                    date = str(receipt_data.get("date", "") or "").strip()
                    card_last4 = str(receipt_data.get("card_last4", "") or "0000").strip()

                    # Intercept and correct masked card sequence placeholders or zeroes
                    if not card_last4 or card_last4 == "0000" or "*" in card_last4 or "x" in card_last4.lower():
                        logger.warning(f"⚠️ LLM returned generic masked card sequence '{card_last4}'. Executing programmatic regex lookup.")
                        card_last4 = extract_card_last4_from_text(body) or "0000"

                    # Intercept invalid systemic boilerplate elements from vendor field
                    if not vendor or vendor.lower().strip() in _INVALID_VENDOR_PHRASES:
                        logger.warning(f"⚠️ LLM extracted invalid boilerplate vendor '{vendor}'. Forcing pattern extraction.")
                        vendor = extract_vendor_from_description(body) or extract_vendor_from_text(body) or ""

                    if amount <= 0:
                        amount = extract_amount_from_text(body)
                    if not date:
                        date = extract_date_from_text(body)
                    description = f"{vendor} — {subject}" if vendor else subject

                action = config.get_default_action(primary_category).upper()
                requires_action = prompt_manager.get_requires_action(primary_category)
                
                if action == "DELETE":
                    action = "READ"

                # Promotional mail the LLM mislabelled as a purchase: never GENERATE/auto-read it, keep it
                # unread so the user can review and correct the category.
                if primary_category in config.get_generate_categories() and action == "GENERATE":
                    _promo = promo_reason(msg, subject, body)
                    if _promo:
                        policy_note = f"promo_guard: {_promo}; kept unread for review"
                        action = "KEEP"
                        requires_action = True

                # 🛡️ READ-POLICY GATE (gmail/safety.py). Runs before the learners
                # below so they learn the corrected KEEP, not the raw LLM verdict
                # (otherwise a domain like transunion.com would be taught "READ").
                # (policy_note is initialised before the promo guard above)
                if action == "READ":
                    _decision = evaluate_read({
                        "msg": msg, "sender": sender, "subject": subject,
                        "primary_category": primary_category, "confidence": confidence,
                    })
                    if not _decision.allowed:
                        policy_note = f"safety_override[{_decision.code}]: {_decision.detail}; kept unread for review"
                        action = "KEEP"
                        requires_action = True

                is_important = action in ("KEEP", "GENERATE")
                logger.debug(f"📧 {msg['id'][:10]}… → {primary_category} → {action.lower()} (conf: {confidence:.2f}) for {masked_sender}")

                # Structured pattern-learning triggers (Strict filtering against boilerplate vendors)
                if _is_learning_enabled() and amount > 0 and vendor and vendor.lower().strip() not in _INVALID_VENDOR_PHRASES:
                    if primary_category in config.get_generate_categories() or action == "GENERATE":
                        logger.debug(f"🔮 Bypassing pattern.json creation for {sender} (Forcing pure LLM pipeline).")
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
                    "reason": f"{source}: {llm_reason} (conf: {confidence:.2f})" + (f" | {policy_note}" if policy_note else ""),
                    "classification_source": source,
                    "llm_used": used_llm,
                    "confidence": confidence,
                    "needs_review": bool(policy_note),
                    "review_reason": policy_note,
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
                    "importance": "important", "category": primary_category.lower(),
                    "primary_category": primary_category,
                    "subcategory": "", "action": "keep", "vendor": "", "amount": 0, "date": "",
                    "card_last4": "0000", "description": "", "requires_action": True, "priority": "low",
                    "reason": f"error: {e}",
                    "confidence": confidence, "needs_review": True,
                    "llm_used": used_llm,
                    "review_reason": str(e),
                })

        # 🛡️ SAFETY OVERRIDE (see gmail/safety.py): runs after EVERY classification
        # path (user rule, LLM) so no rule or model output can
        # cause government / identity / health / tax / legal / security mail - or any
        # low-confidence guess - to be auto-marked read. Flips action=read -> keep
        # and flags the item for user review.
        for item in classified:
            enforce_read_policy(item)

        pm_stats = prompt_manager.get_stats()
        logger.debug(f"📊 PromptManager: {pm_stats['lookup_size']} domains mapped, {pm_stats['template_cache_size']} templates")
        stats = _structured_cache.get_stats()
        logger.debug(f"📊 Cache: {stats.get('total_patterns', 0)} patterns")
        learner_stats = learner.get_stats()
        logger.debug(f"📚 Self-Learning: {learner_stats.get('total_domains', 0)} domains, {learner_stats.get('total_emails_learned', 0)} emails")
        
        routing["llm_message_fraction"] = (
            routing["llm_messages"] / routing["messages"] if routing["messages"] else 0.0
        )
        logger.debug(
            "Classification routing: messages=%d rules=%d ml=%d ml_shadow=%d llm_classification=%d "
            "llm_extraction=%d llm_messages=%d (%.1f%%)",
            routing["messages"], routing["rules"], routing["ml"], routing["ml_shadow"], routing["llm_classification"],
            routing["llm_extraction"], routing["llm_messages"], 100 * routing["llm_message_fraction"],
        )
        return {"classified": classified, "errors": errors, "classification_routing": routing}

    return classify_email