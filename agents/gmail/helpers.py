# ai_agent/agents/gmail/helpers.py
"""Helper functions for email parsing and extraction."""

print("🟡 LOADING helpers.py - VERSION WITH extract_transaction_with_llm")  # Add this
import base64
import json
import logging
import re
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

# Compile regex patterns once (only for structural parsing, not amount/vendor)
_STRIP_CHARS = re.compile(r'[­​‌‍ ⁠ ﻿͏͏]+', re.UNICODE)

# LLM extraction prompt
TRANSACTION_EXTRACTION_PROMPT = """Extract transaction information from this email. Return ONLY valid JSON.

From: {sender}
Subject: {subject}
Body: {body}

Return EXACTLY this JSON structure (use null if not found):
{{
  "vendor": "",
  "amount": 0.00,
  "date": "",
  "card_last4": "0000",
  "description": "",
  "transaction_type": "purchase"
}}

RULES:
- vendor: The merchant/store/company name (e.g., "Amazon", "Wine & Beyond", "Account Payment")
- amount: The total transaction amount as a number (e.g., 20.95). Use the YOUR TOTAL or Total: value if present.
- date: Transaction date in YYYY-MM-DD format if available
- card_last4: Last 4 digits of card used (if applicable)
- description: Brief description of what was purchased/paid for
- transaction_type: "purchase", "payment", "refund", or "transfer"

Look for:
- Dollar amounts ($XX.XX or XX.XX)
- Total lines ("Total:", "YOUR TOTAL", "Amount Paid", "Amount Due")
- Column-spaced table rows like: "Account Payment   1   $20.95   $20.95" — the rightmost dollar value is the total
- Payment confirmation phrases ("payment has been received", "payment confirmed")
- Payment method lines ("Payment Method: AMEX/VISA/MC") — these indicate a real transaction

Return ONLY the JSON object, no other text."""


def get_header(msg: Dict, name: str) -> str:
    """Extract header value from email message."""
    for h in msg.get("payload", {}).get("headers", []):
        if h.get("name", "").lower() == name.lower():
            return h.get("value", "")
    return ""


def get_email_body(msg: Dict, max_chars: int = 4000) -> str:
    """Extract plain-text body from Gmail message."""
    def _walk_parts(parts) -> str:
        collected = []
        for part in parts:
            mime = part.get("mimeType", "")
            if mime == "text/plain":
                raw = part.get("body", {}).get("data", "")
                if raw:
                    text = base64.urlsafe_b64decode(raw).decode("utf-8", errors="ignore")
                    text = _STRIP_CHARS.sub(" ", text).strip()
                    if text:
                        collected.append(text)
            elif mime.startswith("multipart/") and "parts" in part:
                sub = _walk_parts(part["parts"])
                if sub:
                    collected.append(sub)
        return "\n".join(collected)

    body = ""
    try:
        payload = msg.get("payload", {})
        if "parts" in payload:
            body = _walk_parts(payload["parts"])
        elif "body" in payload and "data" in payload["body"]:
            raw = payload["body"]["data"]
            body = base64.urlsafe_b64decode(raw).decode("utf-8", errors="ignore")
            body = _STRIP_CHARS.sub(" ", body).strip()
    except Exception as e:
        logger.warning(f"Error extracting body: {e}")
    return body[:max_chars]


def has_attachment(msg: Dict) -> bool:
    """Detect if email has PDF/image attachments."""
    RECEIPT_MIMES = {"application/pdf", "image/jpeg", "image/png", "image/jpg"}
    
    def _walk(parts):
        for part in parts:
            if part.get("mimeType") in RECEIPT_MIMES:
                if part.get("body", {}).get("attachmentId"):
                    return True
            if part.get("parts") and _walk(part.get("parts")):
                return True
        return False
    
    parts = msg.get("payload", {}).get("parts", [])
    return _walk(parts)


def download_attachments(service, msg: Dict, dest_dir: Path) -> List[str]:
    """Download all PDF/image attachments."""
    paths = []
    msg_id = msg["id"]
    
    def _walk(parts):
        for part in parts:
            if part.get("parts"):
                _walk(part.get("parts"))
                continue
            mime = part.get("mimeType", "")
            if mime not in ("application/pdf", "image/jpeg", "image/png", "image/jpg"):
                continue
            att_id = part.get("body", {}).get("attachmentId")
            if not att_id:
                continue
            try:
                att = service.users().messages().attachments().get(
                    userId="me", messageId=msg_id, id=att_id
                ).execute()
                data = base64.urlsafe_b64decode(att["data"])
                ext = mime.split("/")[-1].replace("jpeg", "jpg")
                fname = f"{msg_id[:16]}_{att_id[:8]}.{ext}"
                out = dest_dir / fname
                out.write_bytes(data)
                paths.append(str(out))
                logger.info(f"Downloaded: {out.name}")
            except Exception as e:
                logger.error(f"Download failed: {e}")
    
    _walk(msg.get("payload", {}).get("parts", []))
    return paths


def parse_json_response(text: str) -> dict:
    """Parse JSON from LLM response, handling markdown code blocks."""
    if not text:
        return {}
    clean = re.sub(r"```(?:json)?|```", "", text).strip()
    try:
        return json.loads(clean)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", clean, re.DOTALL)
        if m:
            try:
                return json.loads(m.group())
            except json.JSONDecodeError:
                pass
    return {}


def extract_forwarded_sender(body: str) -> str:
    """Extract the original sender from a forwarded email body."""
    if not body:
        return ""
    # Strict: preceded by a forward-marker line
    match = re.search(
        r'(?:[-]{3,}\s*(?:forwarded|original)\s+message\s*[-]{3,}|^>+)\s*\nFrom:\s*(.+)',
        body, re.IGNORECASE | re.MULTILINE
    )
    if match:
        return match.group(1).strip()
    # Loose: any line starting with 'From:' that contains an email address
    match = re.search(r'^From:\s*(.+@.+)', body, re.IGNORECASE | re.MULTILINE)
    return match.group(1).strip() if match else ""


def _normalize_table_body(body: str) -> str:
    """
    Collapse column-spaced table rows (e.g. invoice line items separated by many spaces)
    into a more readable format so the LLM can reliably parse amounts and vendors.

    Input:  "Account Payment                         1                        $20.95 ..."
    Output: "Account Payment | 1 | $20.95 | $20.95"
    """
    lines = body.splitlines()
    normalized = []
    for line in lines:
        # If a line has 3+ consecutive spaces, it's likely a table row — collapse runs
        if re.search(r' {3,}', line):
            # Split on 3+ spaces, strip each cell, rejoin with pipe separator
            cells = [c.strip() for c in re.split(r' {3,}', line) if c.strip()]
            if len(cells) >= 2:
                normalized.append(" | ".join(cells))
                continue
        normalized.append(line)
    return "\n".join(normalized)


def extract_transaction_with_llm(sender, subject, body, llm_client, max_body_chars=2000):
    """
    Extract transaction details using LLM.
    Returns dict with vendor, amount, date, card_last4.
    """
    import json
    import re
    import logging
    logger = logging.getLogger(__name__)
    
    # Truncate body if needed
    if len(body) > max_body_chars:
        body = body[:max_body_chars]
    
    prompt = f"""Extract transaction details from this email. Return ONLY valid JSON.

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

Rules:
- amount: Extract the dollar amount as a number (e.g., $27.54 → 27.54)
- vendor: The merchant/store name
- date: Format as YYYY-MM-DD
- card_last4: Last 4 digits of card number

Return ONLY the JSON object, no explanation."""

    try:
        response = llm_client.generate(prompt)
        
        # Parse JSON response
        import re as regex
        clean = regex.sub(r'```(?:json)?|```', '', response).strip()
        data = json.loads(clean)
        
        # ========== FIX: Safe amount extraction ==========
        amount = data.get("amount")
        
        # Handle None, null, or empty
        if amount is None:
            amount = 0.0
        elif isinstance(amount, str):
            # Remove $, commas, and convert
            amount = amount.replace('$', '').replace(',', '').strip()
            if amount == '':
                amount = 0.0
            else:
                try:
                    amount = float(amount)
                except ValueError:
                    amount = 0.0
        elif isinstance(amount, (int, float)):
            amount = float(amount)
        else:
            amount = 0.0
        
        # ========== FIX: Safe vendor extraction ==========
        vendor = data.get("vendor")
        if vendor is None:
            vendor = ""
        elif not isinstance(vendor, str):
            vendor = str(vendor)
        
        # ========== FIX: Safe date extraction ==========
        date = data.get("date")
        if date is None:
            date = ""
        elif not isinstance(date, str):
            date = str(date)
        
        # ========== FIX: Safe card_last4 extraction ==========
        card_last4 = data.get("card_last4")
        if card_last4 is None:
            card_last4 = "0000"
        else:
            card_last4 = str(card_last4).strip()
            if not card_last4 or card_last4 == "":
                card_last4 = "0000"
        
        logger.info(f"LLM extracted: vendor='{vendor}', amount=${amount}")
        
        return {
            "vendor": vendor,
            "amount": amount,
            "date": date,
            "card_last4": card_last4
        }
        
    except json.JSONDecodeError as e:
        logger.error(f"LLM extraction JSON parse error: {e}")
        # Try to extract with regex as fallback
        return _fallback_extraction(body)
    except Exception as e:
        logger.error(f"LLM extraction failed: {e}")
        return _fallback_extraction(body)


def _fallback_extraction(body: str) -> dict:
    """Fallback regex extraction when LLM fails."""
    import re
    
    result = {
        "vendor": "",
        "amount": 0.0,
        "date": "",
        "card_last4": "0000"
    }
    
    # Try to find amount with dollar sign
    amount_match = re.search(r'\$\s*(\d+\.\d{2})', body)
    if amount_match:
        result["amount"] = float(amount_match.group(1))
    
    # Try to find vendor after 'towards' or in description
    vendor_match = re.search(r'towards\s+(.+?)(?:\.|\n|$)', body, re.IGNORECASE)
    if not vendor_match:
        vendor_match = re.search(r'Transaction Description:\s*(.+?)(?:\n|$)', body, re.IGNORECASE)
    if vendor_match:
        vendor = vendor_match.group(1).strip()
        if vendor.startswith('WWW '):
            vendor = vendor[4:]
        result["vendor"] = vendor
    
    # Try to find date
    date_match = re.search(r'(\w+\s+\d{1,2},\s+\d{4})', body)
    if date_match:
        from datetime import datetime
        try:
            dt = datetime.strptime(date_match.group(1), '%B %d, %Y')
            result["date"] = dt.strftime('%Y-%m-%d')
        except:
            try:
                dt = datetime.strptime(date_match.group(1), '%b %d, %Y')
                result["date"] = dt.strftime('%Y-%m-%d')
            except:
                pass
    
    # Try to find card last 4
    card_match = re.search(r'\*{8,}(\d{4})', body)
    if card_match:
        result["card_last4"] = card_match.group(1)
    
    return result


def extract_amount_from_text(text: str) -> float:
    """
    Legacy regex-based amount extraction (fallback when LLM not available).
    Kept for backward compatibility.
    """
    if not text:
        return 0.0
    
    # Simple fallback - find any dollar amount
    amounts = re.findall(r'\$\s*(\d+\.\d{2})', text)
    if amounts:
        try:
            return max(float(a) for a in amounts)
        except ValueError:
            pass
    
    amounts = re.findall(r'(\d+\.\d{2})\s*(?:USD|CAD)', text)
    if amounts:
        try:
            return max(float(a) for a in amounts)
        except ValueError:
            pass
    
    return 0.0


def extract_vendor_from_text(body: str) -> str:
    """
    Legacy regex-based vendor extraction (fallback when LLM not available).
    Kept for backward compatibility.
    """
    if not body:
        return ""
    
    # Try to find "towards VENDOR" pattern
    match = re.search(r'towards\s+(.+?)(?:\.|$)', body, re.IGNORECASE)
    if match:
        return match.group(1).strip()
    
    # Try to find "thank you for your payment to X"
    match = re.search(r'Thank you for (?:your )?payment to ([^\n\.]+)', body, re.IGNORECASE)
    if match:
        return match.group(1).strip()
    
    return ""


def mark_email_read(service, email_id: str) -> bool:
    """Mark an email as read."""
    # FIX: Validate email_id is not empty
    if not email_id or email_id == "unknown" or email_id == "":
        logger.warning(f"Cannot mark email as read: invalid email_id '{email_id}'")
        return False
    
    try:
        service.users().messages().modify(
            userId="me", id=email_id, body={"removeLabelIds": ["UNREAD"]}
        ).execute()
        return True
    except Exception as e:
        logger.error(f"Failed to mark read {email_id}: {e}")
        return False


# ============================================================================
# NEW FUNCTIONS ADDED BELOW - EXTENDING FUNCTIONALITY WITHOUT OVERWRITING
# ============================================================================

def extract_transaction_from_notification_email(body: str, sender: str = "") -> Dict:
    """
    Extract transaction details from structured notification emails.
    Handles formats like:
    Purchase Amount: $15.17
    Transaction Date: June 06, 2026
    Transaction Description: SQ *INNISFAIL GROWERS
    """
    result = {
        "vendor": "",
        "amount": 0.0,
        "date": "",
        "card_last4": "0000",
        "description": "",
        "transaction_type": "purchase"
    }
    
    if not body:
        return result
    
    # Pattern 1: "Purchase Amount: $15.17"
    amount_match = re.search(r'Purchase Amount:\s*\$?\s*(\d+\.\d{2})', body, re.IGNORECASE)
    if amount_match:
        result["amount"] = float(amount_match.group(1))
    
    # Pattern 2: "Transaction Date: June 06, 2026"
    date_match = re.search(r'Transaction Date:\s*(.+?)(?:\n|$)', body, re.IGNORECASE)
    if date_match:
        date_str = date_match.group(1).strip()
        # Convert "June 06, 2026" to "2026-06-06"
        try:
            from datetime import datetime
            for fmt in ['%B %d, %Y', '%b %d, %Y', '%m/%d/%Y', '%Y-%m-%d']:
                try:
                    dt = datetime.strptime(date_str, fmt)
                    result["date"] = dt.strftime('%Y-%m-%d')
                    break
                except ValueError:
                    continue
        except Exception:
            result["date"] = date_str
    
    # Pattern 3: "Transaction Description: SQ *INNISFAIL GROWERS"
    desc_match = re.search(r'Transaction Description:\s*(.+?)(?:\n|$)', body, re.IGNORECASE)
    if desc_match:
        description = desc_match.group(1).strip()
        result["description"] = description
        # Extract vendor from description
        result["vendor"] = _extract_vendor_from_description(description)
    
    # Pattern 4: "Account: ************98"
    card_match = re.search(r'Account:\s*\*+(\d{4})', body, re.IGNORECASE)
    if card_match:
        result["card_last4"] = card_match.group(1)
    
    # Pattern 5: Check if it's a refund
    if re.search(r'refund|credit|cancellation', body, re.IGNORECASE):
        result["transaction_type"] = "refund"
    
    # Pattern 6: Flag suspicious transactions
    if "don't recognize this transaction" in body.lower() or "please call us" in body.lower():
        result["transaction_type"] = "suspicious"
        logger.warning(f"Suspicious transaction alert: {result}")
    
    return result


def _extract_vendor_from_description(description: str) -> str:
    """
    Extract vendor from transaction description.
    Handles formats like "SQ *INNISFAIL GROWERS" -> "Innisfail Growers"
    """
    if not description:
        return ""
    
    # Handle Square transactions: "SQ *INNISFAIL GROWERS"
    sq_match = re.search(r'SQ\s*\*\s*(.+)', description, re.IGNORECASE)
    if sq_match:
        return sq_match.group(1).strip().title()
    
    # Handle Stripe transactions
    stripe_match = re.search(r'STRIPE\s*\*\s*(.+)', description, re.IGNORECASE)
    if stripe_match:
        return stripe_match.group(1).strip().title()
    
    # Handle PayPal
    paypal_match = re.search(r'PAYPAL\s*\*\s*(.+)', description, re.IGNORECASE)
    if paypal_match:
        return paypal_match.group(1).strip().title()
    
    # Remove common prefixes
    cleaned = re.sub(r'^(AMZN|APL|GOOG|UBER|SBUX|WM)\s*\*\s*', '', description, flags=re.IGNORECASE)
    cleaned = re.sub(r'^\*\s*', '', cleaned)
    
    # Clean up special characters
    vendor = re.sub(r'[^\w\s\.\&]', ' ', cleaned)
    vendor = re.sub(r'\s+', ' ', vendor).strip()
    
    # Title case for readability
    if len(vendor) < 50 and vendor.upper() == vendor:
        vendor = vendor.title()
    
    return vendor


def smart_extract_transaction(email_data: Dict, llm_client = None, use_llm: bool = True) -> Dict:
    """
    Smart extraction that detects email type and routes appropriately.
    Uses your existing extract_transaction_with_llm for complex cases.
    
    Args:
        email_data: Dict with 'sender', 'subject', 'body' keys
        llm_client: Optional LLM client (passed to your existing function)
        use_llm: Whether to use LLM for complex cases
    
    Returns:
        Transaction dict with vendor, amount, date, etc.
    """
    body = email_data.get('body', '')
    sender = email_data.get('sender', '')
    subject = email_data.get('subject', '')
    
    # Check if this is a structured notification email
    if re.search(r'Purchase Amount:|Transaction Description:', body, re.IGNORECASE):
        logger.info("Detected structured notification email, using regex extraction")
        result = extract_transaction_from_notification_email(body, sender)
        
        # If regex extraction got the amount and description, use it
        if result["amount"] > 0 and result["description"]:
            return result
    
    # Otherwise use your existing LLM function
    if use_llm and llm_client:
        logger.info("Using LLM for transaction extraction")
        # Call YOUR existing function - keep it untouched
        return extract_transaction_with_llm(sender, subject, body, llm_client)
    
    # Fallback to your existing legacy functions
    logger.warning("No LLM and not structured, using basic extraction")
    return {
        "vendor": extract_vendor_from_text(body),  # Your existing function
        "amount": extract_amount_from_text(body),   # Your existing function
        "date": "",
        "card_last4": "0000",
        "description": body[:200],
        "transaction_type": "purchase"
    }


def extract_transaction_enhanced(sender: str, subject: str, body: str, llm_client, max_body_chars: int = 3000) -> Dict:
    """
    Enhanced version that tries regex first, then falls back to your existing LLM.
    This doesn't modify your original function - it just adds a pre-processing step.
    """
    # Quick regex check for structured emails
    if re.search(r'Purchase Amount:\s*\$?\s*\d+\.\d{2}', body, re.IGNORECASE):
        regex_result = extract_transaction_from_notification_email(body, sender)
        if regex_result["amount"] > 0 and regex_result["description"]:
            logger.info(f"Regex extracted: {regex_result['vendor']} ${regex_result['amount']}")
            return regex_result
    
    # Fall back to your original function
    return extract_transaction_with_llm(sender, subject, body, llm_client, max_body_chars)


def extract_vendor_from_description_public(description: str, llm_client = None) -> str:
    """
    Public function to extract vendor/merchant name from a transaction description string.
    Uses LLM if available, otherwise falls back to regex patterns.
    
    Args:
        description: Transaction description text (e.g., "AMAZON.COM*MX23A  SEATTLE WA")
        llm_client: Optional LLM client for better extraction
    
    Returns:
        Vendor name as string
    """
    if not description:
        return ""
    
    # Try LLM first if available
    if llm_client:
        prompt = f"""Extract the merchant/vendor name from this transaction description. Return ONLY the vendor name, nothing else.

Transaction description: {description}

Rules:
- Extract the core merchant name (e.g., "Amazon.com", "Walmart", "Starbucks")
- Remove transaction IDs, locations, and metadata
- Remove special characters like *, #, etc.
- Return just the vendor name, no explanation

Examples:
- "AMAZON.COM*MX23A  SEATTLE WA" -> "Amazon.com"
- "WM SUPERCENTER #1234 ANYTOWN USA" -> "Walmart Supercenter"
- "SBUX*1234567890 COFFEE SHOP" -> "Starbucks"
- "UBER *TRIP 9/25 NYC" -> "Uber"
- "SQ *INNISFAIL GROWERS" -> "Innisfail Growers"

Vendor name:"""
        
        try:
            response = llm_client.generate(prompt)
            vendor = response.strip()
            if vendor and len(vendor) < 100:  # Sanity check
                return vendor
        except Exception as e:
            logger.debug(f"LLM vendor extraction failed: {e}")
    
    # Fallback to regex using our internal function
    return _extract_vendor_from_description(description)


def enrich_transaction_with_vendor(transaction: Dict, llm_client = None) -> Dict:
    """
    Enrich a transaction dict by extracting/improving vendor name from description.
    
    Args:
        transaction: Dict with at least 'description' field
        llm_client: Optional LLM client for better extraction
    
    Returns:
        Updated transaction dict with 'vendor' field added/updated
    """
    if not isinstance(transaction, dict):
        return transaction
    
    description = transaction.get('description', '') or transaction.get('merchant', '') or transaction.get('vendor', '')
    
    if description and not transaction.get('vendor'):
        transaction['vendor'] = extract_vendor_from_description_public(description, llm_client)
    
    return transaction
def extract_vendor_from_description(body: str) -> str:
    """
    Extract vendor name from email body, specifically looking for Transaction Description field.
    Used by classify.py as a fallback when LLM fails to extract vendor.
    
    Args:
        body: Email body text
        
    Returns:
        Vendor name as string, or empty string if not found
    """
    if not body:
        return ""
    
    # Look for "Transaction Description: SQ *INNISFAIL GROWERS"
    desc_match = re.search(r'Transaction Description:\s*(.+?)(?:\n|$)', body, re.IGNORECASE)
    if desc_match:
        description = desc_match.group(1).strip()
        
        # Handle Square transactions: "SQ *INNISFAIL GROWERS" -> "Innisfail Growers"
        sq_match = re.search(r'SQ\s*\*\s*(.+)', description, re.IGNORECASE)
        if sq_match:
            return sq_match.group(1).strip().title()
        
        # Handle other payment processors
        processor_match = re.search(r'(STRIPE|PAYPAL|AMZN|APL|GOOG|UBER|SBUX|WM)\s*\*\s*(.+)', description, re.IGNORECASE)
        if processor_match:
            return processor_match.group(2).strip().title()
        
        # Clean up and return
        cleaned = re.sub(r'[*#]', ' ', description)
        cleaned = re.sub(r'\s+', ' ', cleaned).strip()
        return cleaned
    
    # Also look for "Merchant:", "Vendor:" patterns
    merchant_match = re.search(r'Merchant:\s*(.+?)(?:\n|$)', body, re.IGNORECASE)
    if merchant_match:
        return merchant_match.group(1).strip()
    
    vendor_match = re.search(r'Vendor:\s*(.+?)(?:\n|$)', body, re.IGNORECASE)
    if vendor_match:
        return vendor_match.group(1).strip()
    
    return ""
def extract_description(data: dict) -> str:
    """Safely extract description from LLM response."""
    description = data.get("description", "")
    if description is None:
        return ""
    return str(description).strip()