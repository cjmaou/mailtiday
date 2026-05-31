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


def extract_transaction_with_llm(sender: str, subject: str, body: str, llm_client, max_body_chars: int = 3000) -> Dict:
    """
    Extract transaction information using LLM.
    Returns dict with vendor, amount, date, card_last4, description, transaction_type.
    """
    if not llm_client:
        logger.warning("No LLM client provided for extraction")
        return {"vendor": "", "amount": 0.0, "date": "", "card_last4": "0000", "description": "", "transaction_type": "purchase"}
    
    # Truncate body if too long, then normalise table formatting
    truncated_body = body[:max_body_chars] if len(body) > max_body_chars else body
    truncated_body = _normalize_table_body(truncated_body)
    
    prompt = TRANSACTION_EXTRACTION_PROMPT.format(
        sender=sender[:200],
        subject=subject[:200],
        body=truncated_body
    )
    
    try:
        response = llm_client.generate(prompt)
        logger.debug(f"LLM extraction response: {response[:300]}")
        data = parse_json_response(response)
        
        # Validate and sanitize
        result = {
            "vendor": data.get("vendor", ""),
            "amount": float(data.get("amount", 0.0)),
            "date": data.get("date", ""),
            "card_last4": str(data.get("card_last4", "0000"))[-4:],  # Ensure only last 4
            "description": data.get("description", ""),
            "transaction_type": data.get("transaction_type", "purchase")
        }
        
        logger.info(f"LLM extracted: vendor='{result['vendor']}', amount=${result['amount']:.2f}")
        return result
        
    except Exception as e:
        logger.error(f"LLM extraction failed: {e}")
        return {"vendor": "", "amount": 0.0, "date": "", "card_last4": "0000", "description": "", "transaction_type": "purchase"}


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
    try:
        service.users().messages().modify(
            userId="me", id=email_id, body={"removeLabelIds": ["UNREAD"]}
        ).execute()
        return True
    except Exception as e:
        logger.error(f"Failed to mark read {email_id}: {e}")
        return False