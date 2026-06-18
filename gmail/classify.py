# ai_agent/gmail/classify.py
"""
Email classification node.

Pipeline per email
──────────────────
1. preprocessor.preprocess_email()   — normalise / unwrap forwarded emails
2. structured_pattern_cache          — fast path: known sender pattern → skip LLM
3. LLM classification                — general taxonomy prompt + few-shot dataset
4. Action mapping                    — requires_action + categories → action string
5. Pattern learning                  — teach cache from LLM result for next time
"""

import json
import logging
from typing import Dict

from .state import GmailState
from .helpers import (
    get_header, get_email_body, has_attachment,
    parse_json_response,
    _normalize_table_body,
    extract_vendor_from_description,
)
from .preprocessor import preprocess_email
from .structured_pattern_cache import get_structured_cache

logger = logging.getLogger(__name__)

# ── Prompt + dataset loaded once at import time ────────────────────────────────

# Loaded from encrypted file
def _load_system_prompt():
    """Load system prompt from encrypted file."""
    try:
        from pathlib import Path
        from cryptography.fernet import Fernet
        from config.settings import get_settings
        import json
        import logging
        
        settings = get_settings()
        cipher = Fernet(settings.encryption_key.encode())
        prompts_file = Path("gmail/classification_prompts.enc")
        
        if prompts_file.exists():
            encrypted = prompts_file.read_bytes()
            decrypted = cipher.decrypt(encrypted)
            data = json.loads(decrypted)
            return data.get("system_prompt", "")
    except Exception as e:
        logging.error(f"Failed to load system prompt: {e}")
    return ""

def _load_few_shot_examples():
    """Load few-shot examples from encrypted file."""
    try:
        from pathlib import Path
        from cryptography.fernet import Fernet
        from config.settings import get_settings
        import json
        import logging
        
        settings = get_settings()
        cipher = Fernet(settings.encryption_key.encode())
        prompts_file = Path("gmail/classification_prompts.enc")
        
        if prompts_file.exists():
            encrypted = prompts_file.read_bytes()
            decrypted = cipher.decrypt(encrypted)
            data = json.loads(decrypted)
            return data.get("few_shot_examples", [])
    except Exception as e:
        logging.error(f"Failed to load few-shot examples: {e}")
    return []

_CLASSIFICATION_SYSTEM_PROMPT = _load_system_prompt()
_FEW_SHOT_EXAMPLES = _load_few_shot_examples()


# Categories where requires_action=false → mark as read
_READ_CATEGORIES = {
    "SPAM_ABUSE", "SALES_MARKETING", "AUTOMATED", "SOCIAL_MEDIA",
}

# Categories that ALWAYS require action regardless of requires_action field
_ALWAYS_ACTION_CATEGORIES = {
    "ACCOUNT_SECURITY", "FINANCE", "WORK", "HEALTH", "GOVERNMENT_LEGAL",
}

# Initialize structured pattern cache (fast path for bank transactions)
_structured_cache = get_structured_cache()


def _build_classification_prompt(sender: str, subject: str, body: str) -> str:
    """Build the few-shot classification prompt."""
    examples_text = ""
    for ex in _FEW_SHOT_EXAMPLES:
        e = ex["email"]
        o = ex["output"]
        examples_text += (
            f'Email: From={e["from"]} Subject="{e["subject"]}" Body="{e["body"][:100]}"\n'
            f'Output: {json.dumps(o)}\n\n'
        )

    return (
        f"{_CLASSIFICATION_SYSTEM_PROMPT}\n\n"
        f"Examples:\n{examples_text}"
        f"Now classify this email:\n"
        f"From: {sender[:200]}\n"
        f"Subject: {subject[:200]}\n"
        f"Body: {body[:1500]}\n\n"
        f"Output:"
    )


def _map_to_action(primary_category: str, requires_action: bool, amount: float = 0) -> str:
    """
    Map LLM classification output to a pipeline action string.

    Actions:
      generate  — create expense receipt (bank transaction with amount)
      download  — download attachment receipt
      read      — mark as read (not important)
      keep      — keep unread (important, needs attention)
    """
    # Bank transaction with amount → expense pipeline regardless of category
    if amount > 0 and primary_category == "FINANCE":
        return "generate"

    # Categories that always get marked read
    if primary_category in _READ_CATEGORIES:
        return "read"

    # Categories that always need action
    if primary_category in _ALWAYS_ACTION_CATEGORIES:
        return "keep"

    # All others: trust requires_action from LLM
    return "keep" if requires_action else "read"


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
                        f"📨 Forwarded email resolved: "
                        f"{email_data['original_sender'][:40]} → {sender[:40]}"
                    )

                # ── STEP 2: Structured pattern cache (fast path) ─────────────
                pattern, extraction = _structured_cache.get_pattern_with_fallback(
                    sender, subject, body
                )

                if pattern and extraction.success and extraction.amount > 0:
                    logger.info(
                        f"📐 Pattern cache hit: "
                        f"vendor={extraction.vendor} amount=${extraction.amount}"
                    )
                    classified.append({
                        "id":            msg["id"],
                        "msg":           msg,
                        "has_attachment": has_att,
                        "is_forwarded":  is_fwd,
                        "importance":    "important",
                        "category":      "bank_transaction",
                        "primary_category": "FINANCE",
                        "subcategory":   "banking",
                        "action":        "generate",
                        "vendor":        extraction.vendor,
                        "amount":        extraction.amount,
                        "date":          extraction.date,
                        "card_last4":    extraction.card_last4,
                        "description":   extraction.description or f"{extraction.vendor} ${extraction.amount:.2f}",
                        "requires_action": True,
                        "priority":      "medium",
                        "reason":        "structured_pattern_hit",
                    })
                    continue  # skip LLM for this email

                if pattern and not extraction.success:
                    # Pattern matched sender but no amount found → marketing
                    logger.info(f"📐 Pattern hit (no amount): {pattern.pattern_id}")
                    classified.append({
                        "id":            msg["id"],
                        "msg":           msg,
                        "has_attachment": has_att,
                        "is_forwarded":  is_fwd,
                        "importance":    False,
                        "category":      "marketing",
                        "primary_category": "SALES_MARKETING",
                        "subcategory":   "newsletters_business",
                        "action":        "read",
                        "vendor":        "", "amount": 0.0, "date": "",
                        "card_last4":    "0000", "description": "",
                        "requires_action": False,
                        "priority":      "low",
                        "reason":        "structured_pattern_no_amount",
                    })
                    continue

                # ── STEP 3: LLM classification (slow path) ───────────────────
                logger.info(f"🤖 LLM classifying: {sender[:50]} / {subject[:50]}")
                prompt   = _build_classification_prompt(sender, subject, body)
                response = llm_client.generate(prompt)
                data     = parse_json_response(response)

                primary_category = data.get("primary_category", "OTHER")
                subcategory      = data.get("subcategory", "uncategorized")
                priority         = data.get("priority", "low")
                requires_action  = bool(data.get("requires_action", False))
                llm_reason       = data.get("reason", "")

                # Amount/vendor only matter for FINANCE emails
                amount   = 0.0
                vendor   = ""
                date     = ""
                card_last4 = "0000"
                description = ""

                if primary_category == "FINANCE":
                    # Let the existing transaction extraction handle amount/vendor
                    # (structured_pattern_cache will learn from next occurrence)
                    vendor      = extract_vendor_from_description(body)
                    description = f"{vendor} — {subject}" if vendor else subject

                action = _map_to_action(primary_category, requires_action, amount)

                # ── STEP 4: Learn pattern for next time ──────────────────────
                _structured_cache.learn_pattern(
                    sender=sender,
                    subject=subject,
                    body=body,
                    amount_pattern="",   # no amount extracted at classify stage
                    vendor_pattern="",
                )

                is_important = action in ("generate", "keep")

                classified.append({
                    "id":             msg["id"],
                    "msg":            msg,
                    "has_attachment": has_att,
                    "is_forwarded":   is_fwd,
                    "importance":     "important" if is_important else False,
                    "category":       primary_category.lower(),
                    "primary_category": primary_category,
                    "subcategory":    subcategory,
                    "action":         action,
                    "vendor":         vendor,
                    "amount":         amount,
                    "date":           date,
                    "card_last4":     card_last4,
                    "description":    description,
                    "requires_action": requires_action,
                    "priority":       priority,
                    "reason":         f"llm: {llm_reason}",
                })

                logger.info(
                    f"📧 {msg['id'][:10]}… → {primary_category}/{subcategory} "
                    f"requires_action={requires_action} action={action}"
                )

            except Exception as e:
                logger.error(f"Classify error for {msg.get('id', '?')[:10]}: {e}", exc_info=True)
                errors.append(str(e))
                classified.append({
                    "id":             msg.get("id", ""),
                    "msg":            msg,
                    "has_attachment": False,
                    "is_forwarded":   False,
                    "importance":     "important",
                    "category":       "other",
                    "primary_category": "OTHER",
                    "subcategory":    "uncategorized",
                    "action":         "keep",
                    "vendor":         "", "amount": 0, "date": "",
                    "card_last4":     "0000", "description": "",
                    "requires_action": True,
                    "priority":       "low",
                    "reason":         f"error: {e}",
                })

        stats = _structured_cache.get_stats()
        logger.info(
            f"📊 Cache: {stats.get('total_patterns', 0)} patterns | "
            f"hits={sum(1 for c in classified if 'pattern' in c.get('reason',''))} "
            f"llm={sum(1 for c in classified if 'llm' in c.get('reason',''))}"
        )

        return {"classified": classified, "errors": errors}

    return classify_email
