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
from .secure_pattern_cache import get_pattern_cache
from .secure_loader import get_prompt, get_tier
from .secure_loader import SecureLoader
from .classification_chain import create_classification_chain

_secure_loader = SecureLoader()



logger = logging.getLogger(__name__)

# Examples live in a JSON file next to this module so they accumulate over time
_EXAMPLES_FILE = Path(__file__).parent / "classification_examples.json"

# Initialize pattern cache for self-learning
_pattern_cache = get_pattern_cache()


def _load_examples() -> list:
    """Load classification examples from secure storage."""
    return _secure_loader.load_examples()


def _save_example(snippet: str, description: str, result: dict) -> None:
    """Append a new confirmed example to secure storage."""
    examples = _load_examples()
    
    # Avoid exact duplicates
    if any(e.get("snippet") == snippet for e in examples):
        return
    
    examples.append({
        "description": description, 
        "snippet": snippet, 
        "result": result,
        "created": datetime.now().isoformat()
    })
    
    # Keep only last 500 examples to prevent file bloat
    if len(examples) > 500:
        examples = examples[-500:]
    
    _secure_loader.save_examples(examples)
    logger.info(f"Saved new classification example: {description}")


def _build_examples_block() -> str:
    """Render the current examples list as numbered prompt lines."""
    examples = _load_examples()
    if not examples:
        return "(no examples loaded)"
    lines = []
    for i, ex in enumerate(examples, 1):
        result_str = json.dumps(ex["result"])
        lines.append(f'{i}. "{ex["snippet"]}" → {result_str}')
    return "\n".join(lines)


# Load prompts from secure loader (supports dev/community/pro/enterprise tiers)
CLASSIFICATION_PROMPT_TEMPLATE = get_prompt('classification')
EXTRACTION_RETRY_PROMPT = get_prompt('extraction_retry')

# Fallback prompts if secure loader fails (development only)
if not CLASSIFICATION_PROMPT_TEMPLATE:
    CLASSIFICATION_PROMPT_TEMPLATE = """Analyze this email and extract information. Return ONLY valid JSON.

From: {sender}
Subject: {subject}
Body: {body}

Return EXACTLY this JSON structure (use null if not found):
{{
  "category": "bank_transaction",
  "action": "generate",
  "vendor": "",
  "amount": 0.00,
  "date": "",
  "card_last4": "0000"
}}

RULES:
- category:
  * "bank_transaction" for credit card alerts, purchase notifications, bank statements, payment confirmations
  * "vendor_receipt" for emails with PDF/image attachments that are receipts
  * "marketing" for newsletters, promotions, course enrollments, sales, "last chance" emails
  * "personal" for real people emailing you personally (non-promotional)

- action:
  * "generate" for bank_transaction
  * "download" for vendor_receipt
  * "read" for marketing (mark as read but keep in inbox)
  * "keep" for personal (leave unread)

- amount: Extract the dollar amount (e.g., $271.42 → 271.42)
- vendor: Store name (e.g., "WINE & BEYOND SIGNAL", "Amazon", "Starbucks")

EXAMPLES:
{examples}

IMPORTANT: Marketing emails should have action="read".

Return ONLY the JSON object."""

if not EXTRACTION_RETRY_PROMPT:
    EXTRACTION_RETRY_PROMPT = """An email was classified as a bank transaction but the amount or vendor could not be extracted.
Look carefully at the email body and extract the missing fields. Return ONLY valid JSON.

From: {sender}
Subject: {subject}
Body: {body}

Return EXACTLY this JSON structure (use null if not found):
{{
  "vendor": "",
  "amount": 0.00,
  "date": "",
  "card_last4": "0000"
}}

Tips:
- amount: look for "Purchase Amount:", "Total:", "YOUR TOTAL", "Amount Paid:", or any $X.XX value
- vendor: look for "Transaction Description:", "Merchant:", "Vendor:", "towards", or the merchant name
- date: look for "Transaction Date:", "Date:", or date patterns like "June 05, 2026"
- card_last4: look for "************" followed by 4 digits
- For RBC emails: "Purchase Amount:" field contains the dollar amount
- For RBC emails: "Transaction Description:" field contains the vendor name

Return ONLY the JSON object."""


def create_classify_node(llm_client):
    """Create node that classifies emails using Chain of Responsibility with LLM fallback."""
    
    # Initialize the classification chain
    classification_chain = create_classification_chain(llm_client)
    
    # Keep reference to LLM client for fallback
    _llm_client = llm_client
    
    def classify_email(state: GmailState) -> Dict:
        logger.info("gmail.classify › classifying emails with Chain of Responsibility + LLM fallback")
        classified = []
        errors = []

        for msg in state.get("raw_messages", []):
            try:
                sender = get_header(msg, "From")
                subject = get_header(msg, "Subject")
                body = get_email_body(msg, 1500)
                has_att = has_attachment(msg)

                forwarded_sender = extract_forwarded_sender(body)
                effective_sender = forwarded_sender if forwarded_sender else sender

                # ============================================================
                # STEP 1: Try Chain of Responsibility first
                # ============================================================
                email_data = {
                    "sender": effective_sender,
                    "subject": subject,
                    "body": body,
                    "has_attachment": has_att,
                }
                
                chain_result = classification_chain.classify(email_data)
                
                category = chain_result.get("category", "other")
                action = chain_result.get("action", "keep")
                vendor = chain_result.get("vendor", "")
                amount = chain_result.get("amount", 0)
                date = chain_result.get("date", "")
                card_last4 = chain_result.get("card_last4", "0000")
                reason = chain_result.get("reason", "")
                
                # ============================================================
                # STEP 2: If chain didn't get amount for bank_transaction, use LLM
                # ============================================================
                if category == "bank_transaction" and amount == 0:
                    logger.info("Chain didn't extract amount, falling back to LLM")
                    
                    # Build prompt with examples
                    prompt = CLASSIFICATION_PROMPT_TEMPLATE.format(
                        sender=effective_sender[:200],
                        subject=subject[:200],
                        body=body[:1500],
                        examples=_build_examples_block(),
                    )
                    
                    response = _llm_client.generate(prompt)
                    logger.debug(f"LLM response: {response[:300]}")
                    data = parse_json_response(response)
                    
                    amount = data.get("amount", 0)
                    try:
                        amount = float(amount)
                    except (ValueError, TypeError):
                        amount = 0
                    
                    vendor = data.get("vendor", "") or vendor
                    category = data.get("category", category)
                    action = data.get("action", action)
                    date = data.get("date", date)
                    card_last4 = data.get("card_last4", card_last4)
                    reason = f"llm_fallback_{reason}"
                    
                    # If LLM succeeded, learn the pattern for next time
                    if amount > 0 and vendor:
                        from .secure_pattern_cache import get_pattern_cache
                        pattern_cache = get_pattern_cache()
                        pattern_cache.learn(body, subject, {
                            "vendor": vendor,
                            "amount": amount,
                            "category": category,
                            "action": action,
                            "date": date,
                            "card_last4": card_last4
                        })
                        logger.info(f"📚 Learned pattern from LLM: {vendor} ${amount}")
                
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
                    "card_last4": str(card_last4),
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
                    "reason": f"error: {e}",
                })

        return {"classified": classified, "errors": errors}

    return classify_email