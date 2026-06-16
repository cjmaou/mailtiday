# ai_agent/agents/gmail/classify.py

"""LLM-based email classification node with self-learning pattern cache."""

import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from .state import GmailState
from .helpers import (
    get_header, get_email_body, has_attachment,
    extract_forwarded_sender, parse_json_response,
    _normalize_table_body, extract_vendor_from_description,
)
from .secure_loader import get_prompt, get_examples, add_example, get_tier
from .structured_pattern_cache import get_structured_cache

logger = logging.getLogger(__name__)

# Load prompts from encrypted file (no hardcoded fallback)
CLASSIFICATION_PROMPT_TEMPLATE = get_prompt("classification")
EXTRACTION_RETRY_PROMPT = get_prompt("extraction_retry")

# Validate prompts loaded
if not CLASSIFICATION_PROMPT_TEMPLATE:
    raise ValueError("CLASSIFICATION_PROMPT_TEMPLATE not loaded from secure_loader")
if not EXTRACTION_RETRY_PROMPT:
    raise ValueError("EXTRACTION_RETRY_PROMPT not loaded from secure_loader")

logger.info(f"Loaded classification prompt: {len(CLASSIFICATION_PROMPT_TEMPLATE)} chars")
logger.info(f"Loaded extraction prompt: {len(EXTRACTION_RETRY_PROMPT)} chars")

# Initialize structured pattern cache
_structured_cache = get_structured_cache()


def _build_examples_block() -> str:
    """Render the current examples list as numbered prompt lines."""
    examples = get_examples()
    if not examples:
        return "(no examples loaded)"
    lines = []
    for i, ex in enumerate(examples, 1):
        result_str = json.dumps(ex["result"])
        lines.append(f'{i}. "{ex["snippet"]}" → {result_str}')
    return "\n".join(lines)


def create_classify_node(llm_client):
    """Create node that classifies emails using Chain of Responsibility + structured patterns."""

    def classify_email(state: GmailState) -> Dict:
        logger.info("gmail.classify › classifying emails with Chain of Responsibility + structured patterns")
        classified = []
        errors = []

        for msg in state.get("raw_messages", []):
            data = {}  # Initialize for description field
            try:
                sender = get_header(msg, "From")
                subject = get_header(msg, "Subject")
                body = get_email_body(msg, 1500)
                has_att = has_attachment(msg)

                forwarded_sender = extract_forwarded_sender(body)
                effective_sender = forwarded_sender if forwarded_sender else sender

                # ============================================================
                # STEP 1: Try structured pattern cache (fast path)
                # ============================================================
                email_data = {
                    "sender": effective_sender,
                    "subject": subject,
                    "body": body,
                    "has_attachment": has_att,
                    "email_id": msg["id"],
                    "raw_msg": msg
                }
                
                # Get pattern and attempt extraction
                pattern, extraction = _structured_cache.get_pattern_with_fallback(
                    effective_sender, subject, body
                )
                
                if pattern and extraction.success and extraction.amount > 0:
                    # Cache hit with amount - bank transaction
                    logger.info(f"📐 STRUCTURED PATTERN HIT: amount=${extraction.amount}, vendor={extraction.vendor}")
                    category = "bank_transaction"
                    action = "generate"
                    vendor = extraction.vendor
                    amount = extraction.amount
                    date = extraction.date
                    card_last4 = extraction.card_last4
                    description = extraction.description or f"{vendor} ${amount:.2f}"
                    reason = "structured_pattern_hit"
                    
                elif pattern and not extraction.success:
                    # Pattern matched but no amount (marketing, trade confirmation)
                    logger.info(f"📐 STRUCTURED PATTERN HIT (no amount): {pattern.pattern_id}")
                    category = "marketing"
                    action = "read"
                    vendor = ""
                    amount = 0.0
                    date = ""
                    card_last4 = "0000"
                    description = ""
                    reason = "structured_pattern_no_amount"
                    
                else:
                    # ============================================================
                    # STEP 2: No pattern - use LLM (slow path)
                    # ============================================================
                    logger.info("No structured pattern, using LLM")
                    
                    prompt = CLASSIFICATION_PROMPT_TEMPLATE.format(
                        sender=effective_sender[:200],
                        subject=subject[:200],
                        body=body[:1500],
                        examples=_build_examples_block(),
                    )
                    
                    response = llm_client.generate(prompt)
                    logger.debug(f"LLM response: {response[:300]}")
                    data = parse_json_response(response)
                    
                    amount = data.get("amount", 0)
                    try:
                        amount = float(amount)
                    except (ValueError, TypeError):
                        amount = 0
                    
                    category = data.get("category", "other")
                    action = data.get("action", "")
                    vendor = data.get("vendor", "")
                    date = data.get("date", "")
                    card_last4 = str(data.get("card_last4", "0000"))
                    description = data.get("description", "")
                    reason = "llm_classification"
                    
                    # Learn pattern for future
                    if amount > 0 and vendor:
                        # Create regex patterns based on where values were found
                        amount_pattern = _create_amount_pattern(body, amount)
                        vendor_pattern = _create_vendor_pattern(body, vendor)
                        
                        _structured_cache.learn_pattern(
                            sender=effective_sender,
                            subject=subject,
                            body=body,
                            amount_pattern=amount_pattern,
                            vendor_pattern=vendor_pattern
                        )
                        logger.info(f"📚 Learned new structured pattern: {vendor} ${amount}")
                    
                    # Save example for future prompts
                    # Learn pattern for future (BOTH bank transactions AND marketing)
                    # Always learn patterns for any successful classification
                    if category and action:
                        # For bank transactions with amount, create regex patterns
                        if amount > 0 and vendor:
                            amount_pattern = _create_amount_pattern(body, amount)
                            vendor_pattern = _create_vendor_pattern(body, vendor)
                        else:
                            # For marketing/trade confirmations, use empty patterns
                            amount_pattern = ''
                            vendor_pattern = ''
                        
                        _structured_cache.learn_pattern(
                            sender=effective_sender,
                            subject=subject,
                            body=body,
                            amount_pattern=amount_pattern,
                            vendor_pattern=vendor_pattern
                        )
                        logger.info(f"📚 Learned new structured pattern: {category}/{action} - {vendor if vendor else 'no vendor'}")

                # ============================================================
                # STEP 3: Ensure correct actions
                # ============================================================
                if category == "marketing" and action != "read":
                    action = "read"

                if not action:
                    action_map = {
                        "bank_transaction": "generate",
                        "vendor_receipt": "download",
                        "marketing": "read",
                        "personal": "keep",
                    }
                    action = action_map.get(category, "read")
                
                # ============================================================
                # STEP 4: Build classified entry
                # ============================================================
                classified.append({
                    "id": msg["id"],
                    "msg": msg,
                    "has_attachment": has_att,
                    "importance": "important" if amount > 0 or category in ["bank_transaction", "personal"] else False,
                    "category": category,
                    "action": action,
                    "vendor": vendor,
                    "amount": amount,
                    "date": date,
                    "card_last4": card_last4,
                    "description": description,
                    "reason": reason,
                })

                logger.info(f"📧 {msg['id'][:10]}... → {category}/{action} (${amount:.2f}) - {reason}")

            except Exception as e:
                logger.error(f"Classify error: {e}")
                errors.append(str(e))
                classified.append({
                    "id": msg.get("id", ""),
                    "msg": msg,
                    "has_attachment": False,
                    "importance": "important",
                    "category": "other",
                    "action": "keep",
                    "vendor": "", "amount": 0, "date": "", "card_last4": "0000",
                    "description": "",
                    "reason": f"error: {e}",
                })

        # Log cache statistics
        stats = _structured_cache.get_stats()
        logger.info(f"📊 Structured pattern cache stats: {stats.get('total_patterns', 0)} patterns")
        
        return {"classified": classified, "errors": errors}

    return classify_email


def _create_amount_pattern(body: str, amount: float) -> str:
    """Create regex pattern to find amount in similar emails."""
    amount_str = f"{amount:.2f}"
    if amount_str in body:
        idx = body.find(amount_str)
        context = body[max(0, idx-40):min(len(body), idx+40)]
        if 'Purchase Amount:' in context:
            return r'Purchase Amount:\s*\$?(\d+\.\d{2})'
        elif 'charged' in context:
            return r'charged\s*\$?(\d+\.\d{2})'
        elif 'Total:' in context:
            return r'Total:\s*\$?(\d+\.\d{2})'
    return r'\$\s*(\d+\.\d{2})'


def _create_vendor_pattern(self, body: str, vendor: str) -> str:
    """Create regex pattern to find vendor in similar emails."""
    if vendor and vendor in body:
        idx = body.find(vendor)
        context = body[max(0, idx-50):min(len(body), idx+30)]
        if 'Transaction Description:' in context:
            return r'Transaction Description:\s*(.+?)(?:\n|$)'
        elif 'Merchant:' in context:
            return r'Merchant:\s*(.+?)(?:\n|$)'
        elif 'towards' in context:
            return r'towards\s+(.+?)(?:\.|\n|$)'
    return r''