# ai_agent/agents/gmail/classify.py

"""LLM-based email classification node."""
import logging
from typing import Dict

from .state import GmailState
from .helpers import (
    get_header, get_email_body, has_attachment,
    extract_forwarded_sender, parse_json_response,
    extract_amount_from_text, extract_vendor_from_text
)

logger = logging.getLogger(__name__)

CLASSIFICATION_PROMPT = """Analyze this email and extract information. Return ONLY valid JSON.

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
  * "bank_transaction" for credit card alerts, purchase notifications, bank statements
  * "vendor_receipt" for emails with PDF/image attachments that are receipts
  * "marketing" for newsletters, promotions, course enrollments, sales, "last chance" emails, webinar invites, educational content trying to sell something
  * "personal" for real people emailing you personally (non-promotional)

- action: 
  * "generate" for bank_transaction
  * "download" for vendor_receipt  
  * "read" for marketing (mark as read but keep in inbox)
  * "keep" for personal (leave unread)

- amount: Extract the dollar amount (e.g., $271.42 → 271.42) - ONLY for bank_transaction
- vendor: Store name (e.g., "WINE & BEYOND SIGNAL", "Amazon", "Starbucks")

EXAMPLES:
1. "purchase of $271.42 was made towards WINE & BEYOND SIGNAL" → {{"category": "bank_transaction", "action": "generate", "amount": 271.42, "vendor": "WINE & BEYOND SIGNAL"}}
2. "Your Amazon receipt" with attachment → {{"category": "vendor_receipt", "action": "download", "vendor": "Amazon"}}
3. "Last Call: In 6 months, your speaking confidence could look like this" with "enrollment closes tonight" → {{"category": "marketing", "action": "read"}}
4. "50% off sale - limited time" → {{"category": "marketing", "action": "read"}}
5. "Hey John, want to grab coffee?" from a friend → {{"category": "personal", "action": "keep"}}

IMPORTANT: Marketing emails (newsletters, promotions, course deadlines, sales) should have action="read" (mark as read but keep in inbox)

Return ONLY the JSON object."""


def create_classify_node(llm_client):
    """Create node that classifies emails using LLM."""
    
    def classify_email(state: GmailState) -> Dict:
        logger.info("gmail.classify › classifying emails with LLM")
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
                
                prompt = CLASSIFICATION_PROMPT.format(
                    sender=effective_sender[:200],
                    subject=subject[:200],
                    body=body[:1500]
                )
                
                response = llm_client.generate(prompt)
                logger.debug(f"LLM response: {response[:300]}")
                data = parse_json_response(response)
                
                amount = data.get("amount", 0)
                try:
                    amount = float(amount)
                except (ValueError, TypeError):
                    amount = 0
                
                if amount == 0 and body:
                    amount = extract_amount_from_text(body)
                    if amount > 0:
                        logger.info(f"Found amount via regex: ${amount}")
                
                category = data.get("category", "other")
                action = data.get("action", "")
                
                # Ensure marketing emails get read action (mark as read, not archive)
                if category == "marketing" and action != "read":
                    logger.info(f"Overriding action: {action} -> read for marketing email")
                    action = "read"
                
                if not action:
                    action_map = {
                        "bank_transaction": "generate",
                        "vendor_receipt": "download",
                        "marketing": "read",
                        "personal": "keep",
                    }
                    action = action_map.get(category, "read")
                
                vendor = data.get("vendor", "")
                if not vendor and amount > 0:
                    vendor = extract_vendor_from_text(body)
                    if vendor:
                        logger.info(f"Found vendor via regex: {vendor}")
                
                classified.append({
                    "id": msg["id"],
                    "msg": msg,
                    "has_attachment": has_att,
                    "importance": "important" if amount > 0 or category in ["bank_transaction", "personal"] else False,
                    "category": category,
                    "action": action,
                    "vendor": vendor,
                    "amount": amount,
                    "date": data.get("date", ""),
                    "card_last4": str(data.get("card_last4", "0000")),
                    "reason": data.get("reason", ""),
                })
                
                logger.info(f"📧 {msg['id'][:10]}... → category={category}, action={action}, amount=${amount:.2f}")
                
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