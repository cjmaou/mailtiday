# ai_agent/gmail/classify.py
"""
Email classification node.

Pipeline per email
──────────────────
1. preprocessor.preprocess_email()   — normalise / unwrap forwarded emails
2. structured_pattern_cache          — fast path: known sender pattern → skip LLM
3. LLM classification                — general taxonomy prompt + few-shot dataset
4. Action mapping                    — Trust LLM's action, only safety overrides
5. Pattern learning                  — teach cache from LLM result for next time
"""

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
)
from .preprocessor import preprocess_email
from .prompt_secure import get_prompt_cache
from .cache_pattern import get_pattern_cache
from .cache_sender import SenderCache

logger = logging.getLogger(__name__)


# ─── PROMPT MANAGEMENT ──────────────────────────────────────────────────────

def _get_classification_prompt() -> str:
    """
    Get the classification prompt from encrypted cache.
    Falls back to default prompt if cache is unavailable.
    """
    try:
        prompt_cache = get_prompt_cache()
        prompt = prompt_cache.get_prompt()
        if prompt:
            return prompt
    except Exception as e:
        logger.warning(f"Failed to get prompt from cache: {e}")
    
    # Fallback: use default prompt
    from .prompt_loader import get_default_prompt
    return get_default_prompt()


def _get_few_shot_examples() -> list:
    """
    Get few-shot examples from encrypted cache.
    Falls back to default examples if cache is unavailable.
    """
    try:
        prompt_cache = get_prompt_cache()
        examples = prompt_cache.get_examples()
        if examples:
            return examples
    except Exception as e:
        logger.warning(f"Failed to get examples from cache: {e}")
    
    # Fallback: use default examples
    from .prompt_loader import get_default_examples
    return get_default_examples()


def _build_classification_prompt(sender: str, subject: str, body: str) -> str:
    """Build the classification prompt with few-shot examples."""
    system_prompt = _get_classification_prompt()
    examples = _get_few_shot_examples()
    
    examples_text = ""
    for ex in examples:
        e = ex["email"]
        o = ex["output"]
        examples_text += (
            f'Email: From={e["from"]} Subject="{e["subject"]}" Body="{e["body"][:120]}"\n'
            f'Output: {json.dumps(o)}\n\n'
        )
    
    return (
        f"{system_prompt}\n\n"
        f"Examples:\n{examples_text}"
        f"Now classify this email:\n"
        f"From: {sender[:200]}\n"
        f"Subject: {subject[:200]}\n"
        f"Body: {body[:1500]}\n\n"
        f"Output:"
    )


# ─── ACTION MAPPING (DYNAMIC - TRUSTS LLM) ──────────────────────────────────

# Safety overrides (only for critical categories)
_SAFETY_OVERRIDES = {
    "ACCOUNT_SECURITY": "keep",   # Never auto-read security alerts
    "OTHER": "keep",              # Uncategorized → human review
    "SPAM_LOW_VALUE": "delete",   # Spam → delete
}

# Finance subcategories that should always be READ
_FINANCE_READ_SUBCATEGORIES = {
    "investments", "statements", "subscriptions", "investment_alert"
}


def _map_to_action(primary_category: str, subcategory: str,
                   requires_action: bool, amount: float = 0,
                   llm_action: Optional[str] = None) -> str:
    """
    Map LLM output to pipeline action string.
    
    Design Philosophy:
    - Trust the LLM's action by default
    - Only override for safety/security reasons
    - This keeps the system flexible and dynamic
    
    Args:
        primary_category: Category from LLM
        subcategory: Subcategory from LLM
        requires_action: Whether action is required (from LLM)
        amount: Extracted amount (for FINANCE_TRANSACTION)
        llm_action: The action the LLM recommended (from JSON)
    
    Returns:
        One of: generate, download, read, keep, delete
    """
    
    # ─── SAFETY OVERRIDES (always apply) ──────────────────────────────────
    
    # Security alerts: ALWAYS keep, never auto-read
    if primary_category == "ACCOUNT_SECURITY":
        return "keep"
    
    # Uncategorized: keep for human review
    if primary_category == "OTHER":
        return "keep"
    
    # Spam: delete
    if primary_category == "SPAM_LOW_VALUE":
        return "delete"
    
    # ─── FINANCE TRANSACTION OVERRIDE ──────────────────────────────────────
    
    # If transaction has amount, always generate receipt
    if amount > 0 and primary_category == "FINANCE_TRANSACTION":
        return "generate"
    
    # ─── FINANCE INFORMATIONAL ──────────────────────────────────────────────
    
    # Certain finance subcategories should always be READ
    if primary_category == "FINANCE" and subcategory in _FINANCE_READ_SUBCATEGORIES:
        return "read"
    
    # ─── TRUST LLM'S ACTION ────────────────────────────────────────────────
    
    # If LLM provided an action, trust it
    if llm_action and llm_action in ["generate", "download", "read", "keep", "delete"]:
        return llm_action
    
    # Fallback: use requires_action flag
    return "keep" if requires_action else "read"


# ─── HELPERS ────────────────────────────────────────────────────────────────

def _create_amount_pattern(body: str, amount: float) -> str:
    """Create regex pattern to find amount in similar emails."""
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


def _create_vendor_pattern(body: str, vendor: str) -> str:
    """Create regex pattern to find vendor in similar emails."""
    if vendor and vendor in body:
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


def _is_learning_enabled() -> bool:
    """Check if self-learning is enabled via .env."""
    return os.getenv('GMAIL_SELF_LEARN', 'true').lower() == 'true'


def _get_max_learn_patterns() -> int:
    """Get max patterns to learn from .env."""
    try:
        return int(os.getenv('GMAIL_MAX_LEARN_PATTERNS', '1000'))
    except ValueError:
        return 1000


# ─── NODE FACTORY ───────────────────────────────────────────────────────────

# Initialize caches
_structured_cache = get_pattern_cache()
_sender_cache = SenderCache()


def create_classify_node(llm_client):
    """Create the classification node for the Gmail processing graph."""

    def classify_email(state: GmailState) -> Dict:
        logger.info("gmail.classify › classifying emails")
        classified = []
        errors = []

        for msg in state.get("raw_messages", []):
            try:
                # ── Raw fields from Gmail ────────────────────────────────────
                raw_sender  = get_header(msg, "From")
                raw_subject = get_header(msg, "Subject")
                raw_body    = get_email_body(msg, 2000)
                has_att     = has_attachment(msg)

                # ── STEP 1: Pre-process (unwrap forwarded emails) ────────────
                email_data = preprocess_email(
                    msg=msg,
                    raw_subject=raw_subject,
                    raw_sender=raw_sender,
                    raw_body=_normalize_table_body(raw_body),
                )

                sender  = email_data["sender"]
                subject = email_data["subject"]
                body    = email_data["body"]
                is_fwd  = email_data["is_forwarded"]

                if is_fwd:
                    logger.info(
                        f"📨 Forwarded resolved: "
                        f"{email_data['original_sender'][:40]} → {sender[:40]}"
                    )

                # ── STEP 2: Structured pattern cache (fast path) ─────────────
                pattern, extraction = _structured_cache.get(sender, subject, body)

                if pattern and extraction.success and extraction.amount > 0:
                    logger.info(
                        f"📐 Pattern cache hit: "
                        f"vendor={extraction.vendor} amount=${extraction.amount}"
                    )
                    classified.append({
                        "id":               msg["id"],
                        "msg":              msg,
                        "has_attachment":   has_att,
                        "is_forwarded":     is_fwd,
                        "importance":       "important",
                        "category":         "bank_transaction",
                        "primary_category": "FINANCE_TRANSACTION",
                        "subcategory":      "banking",
                        "action":           "generate",
                        "vendor":           extraction.vendor,
                        "amount":           extraction.amount,
                        "date":             extraction.date,
                        "card_last4":       extraction.card_last4,
                        "description":      f"{extraction.vendor} ${extraction.amount:.2f}" if extraction.vendor else f"${extraction.amount:.2f}",
                        "requires_action":  True,
                        "priority":         "medium",
                        "reason":           "structured_pattern_hit",
                    })
                    continue

                # ── STEP 3: LLM classification (slow path) ───────────────────
                logger.info(f"🤖 LLM classifying: {sender[:50]} / {subject[:50]}")
                prompt   = _build_classification_prompt(sender, subject, body)
                
                # ✅ Only log the prompt size, not the content
                logger.info(f"📤 Prompt size: {len(prompt)} characters")
                
                response = llm_client.generate(prompt)
                
                # Log the response for debugging
                logger.debug(f"📤 LLM Response: {response[:200]}...")
                
                data     = parse_json_response(response)

                # ── Parse required fields ─────────────────────────────────────
                primary_category = data.get("category") or data.get("primary_category") or "OTHER"
                primary_category = str(primary_category).strip().upper() or "OTHER"
                subcategory      = data.get("subcategory", "uncategorized")
                priority         = data.get("priority", "low")
                llm_reason       = data.get("reason", "")
                
                # ✅ Get the action directly from LLM
                llm_action = data.get("action", "").lower()
                
                # Parse requires_action (default to True for security)
                requires_action = data.get("requires_action", None)
                if requires_action is None:
                    # If LLM didn't return requires_action, determine based on category
                    if primary_category in [
                        "ACCOUNT_SECURITY",
                        "URGENT_ACTION_REQUIRED",
                        "PERSONAL",
                        "WORK_IMPORTANT",
                        "FINANCE_BILL_DUE",
                        "FINANCE_TAX",
                        "HEALTHCARE",
                        "GOVERNMENT_LEGAL",
                        "TRAVEL_BOOKING",
                        "TRAVEL_STATUS",
                        "HOME_SERVICES"
                    ]:
                        requires_action = True
                    else:
                        requires_action = False

                # ── Extract amount/vendor for FINANCE_TRANSACTION ────────────
                amount      = 0.0
                vendor      = ""
                date        = ""
                card_last4  = "0000"
                description = ""

                if primary_category == "FINANCE_TRANSACTION":
                    try:
                        amount = float(data.get("amount", 0) or 0)
                    except (ValueError, TypeError):
                        amount = 0.0

                    vendor     = str(data.get("vendor", "") or "").strip()
                    date       = str(data.get("date", "") or "").strip()
                    card_last4 = str(data.get("card_last4", "") or "").strip() or "0000"

                    # Regex fallback if the LLM didn't fill in amount/vendor
                    if amount <= 0:
                        amount = extract_amount_from_text(body)
                        if amount > 0:
                            logger.info(f"💰 Regex fallback extracted amount: ${amount}")

                    if not vendor:
                        vendor = (
                            extract_vendor_from_description(body)
                            or extract_vendor_from_text(body)
                        )

                    description = f"{vendor} — {subject}" if vendor else subject

                # ── STEP 4: Map to action (trusts LLM, only safety overrides) ─
                action = _map_to_action(
                    primary_category=primary_category,
                    subcategory=subcategory,
                    requires_action=requires_action,
                    amount=amount,
                    llm_action=llm_action  # ✅ Pass LLM's action through
                )
                
                is_important = action in ("generate", "keep")

                # ── STEP 5: Learn pattern for next time ──────────────────────
                learning_enabled = _is_learning_enabled()
                max_patterns = _get_max_learn_patterns()

                if learning_enabled and amount > 0 and vendor:
                    stats = _structured_cache.get_stats()
                    if stats.get('total_patterns', 0) < max_patterns:
                        amount_pattern = _create_amount_pattern(body, amount)
                        vendor_pattern = _create_vendor_pattern(body, vendor)
                        _structured_cache.learn_pattern(
                            sender=sender, subject=subject, body=body,
                            amount_pattern=amount_pattern, vendor_pattern=vendor_pattern,
                        )
                        logger.info(f"📚 Learned new pattern: {vendor} ${amount}")
                    else:
                        logger.info(f"📚 Max patterns reached ({max_patterns}), skipping learning")

                classified.append({
                    "id":               msg["id"],
                    "msg":              msg,
                    "has_attachment":   has_att,
                    "is_forwarded":     is_fwd,
                    "importance":       "important" if is_important else False,
                    "category":         primary_category.lower(),
                    "primary_category": primary_category,
                    "subcategory":      subcategory,
                    "action":           action,
                    "vendor":           vendor,
                    "amount":           amount,
                    "date":             date,
                    "card_last4":       card_last4,
                    "description":      description,
                    "requires_action":  requires_action,
                    "priority":         priority,
                    "reason":           f"llm: {llm_reason}",
                })

                logger.info(
                    f"📧 {msg['id'][:10]}… → {primary_category}/{subcategory} "
                    f"action={action} (LLM suggested: {llm_action}) "
                    f"requires_action={requires_action}"
                )

            except Exception as e:
                logger.error(f"Classify error {msg.get('id','?')[:10]}: {e}", exc_info=True)
                errors.append(str(e))
                classified.append({
                    "id":               msg.get("id", ""),
                    "msg":              msg,
                    "has_attachment":   False,
                    "is_forwarded":     False,
                    "importance":       "important",
                    "category":         "other",
                    "primary_category": "OTHER",
                    "subcategory":      "uncategorized",
                    "action":           "keep",
                    "vendor":           "", "amount": 0, "date": "",
                    "card_last4":       "0000", "description": "",
                    "requires_action":  True,
                    "priority":         "low",
                    "reason":           f"error: {e}",
                })

        stats = _structured_cache.get_stats()
        logger.info(
            f"📊 Cache: {stats.get('total_patterns', 0)} patterns | "
            f"hits={sum(1 for c in classified if 'pattern' in c.get('reason',''))} "
            f"llm={sum(1 for c in classified if 'llm' in c.get('reason',''))}"
        )
        return {"classified": classified, "errors": errors}

    return classify_email