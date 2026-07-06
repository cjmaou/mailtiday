# ai_agent/gmail/classify.py - LLM only classifies, code decides action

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
from config.category_config import get_category_config
from .prompt_learner import get_prompt_learner

logger = logging.getLogger(__name__)


# ─── PROMPT BUILDING ──────────────────────────────────────────────────────

def _build_classification_prompt(sender: str, subject: str, body: str) -> str:
    """
    Build the classification prompt for LLM.
    LLM only classifies - does NOT decide action.
    """
    config = get_category_config()
    
    system_prompt = f"""You are an email classification AI.

Your task: Classify the email into ONE category from the list below.
Do NOT decide the action. Do NOT generate receipts. Only classify.

CATEGORIES:
{config.get_prompt_categories()}

Return ONLY valid JSON:
{{
  "category": "CATEGORY_NAME",
  "confidence": 0.0-1.0,
  "reason": "short explanation",
  "amount": 0.00,
  "vendor": "",
  "date": "",
  "card_last4": ""
}}

IMPORTANT:
- amount/vendor/date/card_last4: ONLY fill these in if category is FINANCE_TRANSACTION
- For all other categories, leave amount=0.00, vendor="", date="", card_last4=""
- Return JSON only. No extra text."""
    
    return f"{system_prompt}\n\nFrom: {sender}\nSubject: {subject}\nBody: {body[:1500]}\n\nOutput:"


# ─── HELPER FUNCTIONS ─────────────────────────────────────────────────────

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


# ─── NODE FACTORY ──────────────────────────────────────────────────────────

_structured_cache = get_pattern_cache()
_sender_cache = SenderCache()


def create_classify_node(llm_client):
    """Create the classification node for the Gmail processing graph."""

    def classify_email(state: GmailState) -> Dict:
        logger.info("gmail.classify › classifying emails")
        classified = []
        errors = []
        
        config = get_category_config()
        learner = get_prompt_learner()  # Self-learning

        for msg in state.get("raw_messages", []):
            try:
                # ── Raw fields ────────────────────────────────────────────────
                raw_sender = get_header(msg, "From")
                raw_subject = get_header(msg, "Subject")
                raw_body = get_email_body(msg, 2000)
                has_att = has_attachment(msg)

                # ── STEP 1: Pre-process ──────────────────────────────────────
                email_data = preprocess_email(
                    msg=msg,
                    raw_subject=raw_subject,
                    raw_sender=raw_sender,
                    raw_body=_normalize_table_body(raw_body),
                )

                sender = email_data["sender"]
                subject = email_data["subject"]
                body = email_data["body"]
                is_fwd = email_data["is_forwarded"]

                if is_fwd:
                    logger.info(
                        f"📨 Forwarded resolved: "
                        f"{email_data['original_sender'][:40]} → {sender[:40]}"
                    )

                # ── STEP 2: Pattern cache ─────────────────────────────────────
                pattern, extraction = _structured_cache.get(sender, subject, body)

                if pattern and extraction.success and extraction.amount > 0:
                    logger.info(
                        f"📐 Pattern cache hit: "
                        f"vendor={extraction.vendor} amount=${extraction.amount}"
                    )
                    classified.append({
                        "id": msg["id"],
                        "msg": msg,
                        "has_attachment": has_att,
                        "is_forwarded": is_fwd,
                        "importance": "important",
                        "category": "bank_transaction",
                        "primary_category": "FINANCE_TRANSACTION",
                        "subcategory": "banking",
                        "action": "generate",
                        "vendor": extraction.vendor,
                        "amount": extraction.amount,
                        "date": extraction.date,
                        "card_last4": extraction.card_last4,
                        "description": f"{extraction.vendor} ${extraction.amount:.2f}" if extraction.vendor else f"${extraction.amount:.2f}",
                        "requires_action": True,
                        "priority": "medium",
                        "reason": "structured_pattern_hit",
                    })
                    continue

                # ── STEP 3: LLM classification ──────────────────────────────
                logger.info(f"🤖 LLM classifying: {sender[:50]} / {subject[:50]}")
                
                # LLM only classifies - no action decision
                prompt = _build_classification_prompt(sender, subject, body)
                logger.info(f"📤 Prompt size: {len(prompt)} characters")
                response = llm_client.generate(prompt)
                data = parse_json_response(response)

                # ── Parse LLM response ───────────────────────────────────────
                primary_category = data.get("category") or data.get("primary_category") or "OTHER"
                primary_category = str(primary_category).strip().upper()
                confidence = data.get("confidence", 0.5)
                llm_reason = data.get("reason", "")
                
                # ── Extract amount/vendor (only for FINANCE_TRANSACTION) ────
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
                    card_last4 = str(data.get("card_last4", "") or "").strip() or "0000"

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
                else:
                    amount = 0.0
                    vendor = ""
                    date = ""
                    card_last4 = "0000"
                    description = ""

                # ── STEP 4: CODE DECIDES ACTION (not LLM) ──────────────────
                # Read from configuration
                action = config.get_default_action(primary_category)
                requires_action = config.get_requires_action(primary_category)
                is_purchase = config.is_purchase_category(primary_category)
                
                # Force override: DELETE → READ
                if action == "DELETE":
                    action = "READ"
                    logger.info(f"🔒 Forced DELETE → READ for {primary_category}")

                is_important = action in ("KEEP", "GENERATE")

                logger.info(
                    f"📋 Category: {primary_category} → Action: {action} "
                    f"(from config, LLM confidence: {confidence:.2f})"
                )

                # ── STEP 5: Learn pattern (for regex cache) ──────────────────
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
                        logger.info(f"📚 Learned new regex pattern: {vendor} ${amount}")
                    else:
                        logger.info(f"📚 Max patterns reached ({max_patterns}), skipping learning")

                # ── STEP 6: Self-learning prompt builder ─────────────────────
                # Learn from this email to build bank-specific prompts
                if primary_category and action:
                    try:
                        learner.learn_from_email(
                            sender=sender,
                            category=primary_category,
                            action=action.lower(),
                            amount=amount,
                            vendor=vendor,
                            date=date,
                            subject=subject,
                            body=body
                        )
                    except Exception as e:
                        logger.warning(f"Self-learning failed: {e}")

                classified.append({
                    "id": msg["id"],
                    "msg": msg,
                    "has_attachment": has_att,
                    "is_forwarded": is_fwd,
                    "importance": "important" if is_important else False,
                    "category": primary_category.lower(),
                    "primary_category": primary_category,
                    "subcategory": "",
                    "action": action.lower(),
                    "vendor": vendor,
                    "amount": amount,
                    "date": date,
                    "card_last4": card_last4,
                    "description": description,
                    "requires_action": requires_action,
                    "priority": "medium",
                    "reason": f"llm: {llm_reason} (conf: {confidence:.2f})",
                })

                logger.info(
                    f"📧 {msg['id'][:10]}… → {primary_category} → {action} "
                    f"(conf: {confidence:.2f})"
                )

            except Exception as e:
                logger.error(f"Classify error {msg.get('id','?')[:10]}: {e}", exc_info=True)
                errors.append(str(e))
                classified.append({
                    "id": msg.get("id", ""),
                    "msg": msg,
                    "has_attachment": False,
                    "is_forwarded": False,
                    "importance": "important",
                    "category": "other",
                    "primary_category": "OTHER",
                    "subcategory": "",
                    "action": "keep",
                    "vendor": "", "amount": 0, "date": "",
                    "card_last4": "0000", "description": "",
                    "requires_action": True,
                    "priority": "low",
                    "reason": f"error: {e}",
                })

        stats = _structured_cache.get_stats()
        logger.info(
            f"📊 Cache: {stats.get('total_patterns', 0)} patterns | "
            f"hits={sum(1 for c in classified if 'pattern' in c.get('reason',''))} "
            f"llm={sum(1 for c in classified if 'llm' in c.get('reason',''))}"
        )
        
        # Log self-learning stats
        learner_stats = learner.get_stats()
        logger.info(
            f"📚 Self-Learning: {learner_stats.get('total_domains', 0)} domains, "
            f"{learner_stats.get('total_emails_learned', 0)} emails, "
            f"{learner_stats.get('templates_created', 0)} templates"
        )
        
        return {"classified": classified, "errors": errors}

    return classify_email