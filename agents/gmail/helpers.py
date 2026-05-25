# ai_agent/agents/gmail/helpers.py
"""Helper functions for email parsing and extraction."""
import base64
import json
import logging
import re
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

# Compile regex patterns once
_STRIP_CHARS = re.compile(r'[­​‌‍ ⁠ ﻿͏͏]+', re.UNICODE)
_AMOUNT_PATTERNS = [
    r'\$\s*(\d+\.\d{2})',
    r'purchase of [\$]?\s*(\d+\.\d{2})',
    r'amount: [\$]?\s*(\d+\.\d{2})',
    r'total: [\$]?\s*(\d+\.\d{2})',
    r'charged [\$]?\s*(\d+\.\d{2})',
    r'(\d+\.\d{2})\s*USD',
    r'(\d+\.\d{2})\s*CAD',
]


def get_header(msg: Dict, name: str) -> str:
    """Extract header value from email message."""
    for h in msg.get("payload", {}).get("headers", []):
        if h.get("name", "").lower() == name.lower():
            return h.get("value", "")
    return ""


def get_email_body(msg: Dict, max_chars: int = 1500) -> str:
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


def extract_amount_from_text(text: str) -> float:
    """Extract dollar amount from text using regex."""
    if not text:
        return 0.0
    for pattern in _AMOUNT_PATTERNS:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            try:
                return float(match.group(1))
            except ValueError:
                continue
    return 0.0


def extract_vendor_from_text(body: str) -> str:
    """Extract vendor name from email body."""
    if not body:
        return ""
    match = re.search(r'towards\s+(.+?)(?:\.|$)', body, re.IGNORECASE)
    return match.group(1).strip() if match else ""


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