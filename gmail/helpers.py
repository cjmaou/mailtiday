from __future__ import annotations
# gmail/helpers.py

import json
import re
import logging
import base64
from email.header import decode_header
from pathlib import Path
from typing import Dict, Optional, List, Any, Union

logger = logging.getLogger(__name__)


def get_header(msg, header_name: str) -> str:
    """Extract and decode a header from an email.message.Message object
    (the shape produced by imap_client.py's email.message_from_bytes()).

    NOTE: msg is a stdlib email.message.Message, not a Gmail-API-style dict.
    Message.get(name) looks up a real header by name and returns its raw
    (possibly MIME-encoded, e.g. '=?UTF-8?B?...?=') value - it is NOT dict
    key access, so the previous `msg.get('payload', {}).get('headers', [])`
    always silently returned [] here (there's no header literally named
    'payload'), which is why sender/subject always came back empty.
    """
    try:
        raw_value = msg.get(header_name, "")
        if not raw_value:
            return ""

        decoded_parts = decode_header(raw_value)
        decoded_str = ""
        for part, encoding in decoded_parts:
            if isinstance(part, bytes):
                decoded_str += part.decode(encoding or "utf-8", errors="ignore")
            else:
                decoded_str += part
        return decoded_str.strip()
    except Exception:
        return ""


def get_email_body(msg, max_chars: int = 2000) -> str:
    """Extract the plain-text body from an email.message.Message object
    (see note in get_header re: these are stdlib email messages, not
    Gmail-API dicts)."""
    try:
        body = ""

        if msg.is_multipart():
            html_fallback = ""
            for part in msg.walk():
                content_type = part.get_content_type()
                content_disposition = str(part.get("Content-Disposition", ""))
                if "attachment" in content_disposition.lower():
                    continue

                if content_type == "text/plain" and not body:
                    payload = part.get_payload(decode=True)
                    if payload:
                        charset = part.get_content_charset() or "utf-8"
                        body = payload.decode(charset, errors="ignore")
                elif content_type == "text/html" and not html_fallback:
                    payload = part.get_payload(decode=True)
                    if payload:
                        charset = part.get_content_charset() or "utf-8"
                        html_fallback = payload.decode(charset, errors="ignore")

            if not body and html_fallback:
                body = re.sub(r'<[^<]+?>', ' ', html_fallback)
        else:
            payload = msg.get_payload(decode=True)
            if payload:
                charset = msg.get_content_charset() or "utf-8"
                body = payload.decode(charset, errors="ignore")
            else:
                body = msg.get_payload() or ""

        if len(body) > max_chars:
            body = body[:max_chars] + "..."

        return body
    except Exception as e:
        logger.debug(f"Error extracting body: {e}")
        return ""


def has_attachment(msg) -> bool:
    """Check if an email.message.Message has attachments."""
    try:
        if not msg.is_multipart():
            return False
        for part in msg.walk():
            content_disposition = str(part.get("Content-Disposition", ""))
            if "attachment" in content_disposition.lower() or part.get_filename():
                return True
        return False
    except Exception:
        return False


def _normalize_table_body(body: str) -> str:
    """Normalize table body content."""
    body = re.sub(r'\s+', ' ', body)
    return body.strip()


def parse_json_response(response: str) -> Dict:
    """Parse JSON from LLM response, handling markdown code blocks."""
    response = re.sub(r'```json\s*', '', response)
    response = re.sub(r'```\s*', '', response)
    
    try:
        return json.loads(response)
    except json.JSONDecodeError:
        match = re.search(r'\{.*\}', response, re.DOTALL)
        if match:
            try:
                return json.loads(match.group())
            except json.JSONDecodeError:
                pass
        logger.warning(f"Failed to parse JSON from: {response[:200]}...")
        return {}


def extract_transaction_with_llm(sender: str, subject: str, body: str, 
                                  llm_client, max_body_chars: int = 2000) -> Dict:
    """Extract transaction details using LLM."""
    from .prompt_secure import get_prompt_cache
    
    prompt = f"""Extract transaction details from this email.
Return ONLY valid JSON with these fields:
{{
  "amount": 0.00,
  "vendor": "",
  "date": "",
  "card_last4": ""
}}

Email:
From: {sender}
Subject: {subject}
Body: {body[:max_body_chars]}

Return JSON only. If a field is not found, use default values."""
    
    try:
        response = llm_client.generate(prompt)
        data = parse_json_response(response)
        return {
            "amount": data.get("amount", 0.0),
            "vendor": data.get("vendor", ""),
            "date": data.get("date", ""),
            "card_last4": data.get("card_last4", "0000"),
        }
    except Exception as e:
        logger.warning(f"LLM extraction failed: {e}")
        return {"amount": 0.0, "vendor": "", "date": "", "card_last4": "0000"}


def extract_amount_from_text(text: str) -> float:
    """Extract dollar amount from text using regex."""
    patterns = [
        r'\$\s*(\d+\.\d{2})',
        r'(\d+\.\d{2})\s*USD',
        r'(\d+\.\d{2})\s*CAD',
        r'amount:\s*\$?(\d+\.\d{2})',
        r'purchase of\s*\$?(\d+\.\d{2})',
        r'charged\s*\$?(\d+\.\d{2})',
        r'total:\s*\$?(\d+\.\d{2})',
    ]
    
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            try:
                return float(match.group(1))
            except (ValueError, IndexError):
                pass
    return 0.0


def extract_vendor_from_text(text: str) -> Optional[str]:
    """Extract vendor name from text using common patterns."""
    patterns = [
        r'Transaction Description:\s*(.+?)(?:\n|$)',
        r'Merchant:\s*(.+?)(?:\n|$)',
        r'vendor:\s*(.+?)(?:\n|$)',
        r'towards\s+(.+?)(?:\.|\n|$)',
        r'at\s+([A-Z][A-Za-z0-9\-\& ]+?)(?:\s+on\s|\.|$)',
    ]
    
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            vendor = match.group(1).strip()
            if vendor.startswith('WWW '):
                vendor = vendor[4:]
            return vendor
    return None


def extract_vendor_from_description(text: str) -> Optional[str]:
    """Extract vendor from transaction description."""
    match = re.search(r'towards\s+([A-Z][A-Za-z0-9\-\& ]+?)(?:\s+on\s|\.|$)', text, re.IGNORECASE)
    if match:
        return match.group(1).strip()
    
    match = re.search(r'at\s+([A-Z][A-Za-z0-9\-\& ]+?)(?:\s+on\s|\.|$)', text, re.IGNORECASE)
    if match:
        return match.group(1).strip()
    
    return None


# ─── EMAIL MASKING HELPERS ──────────────────────────────────────────────

def mask_email(email: str, mask_username: bool = True, mask_domain: bool = False) -> str:
    """
    Mask email address for privacy in logs.
    
    Examples:
        >>> mask_email("john.doe@gmail.com")
        "j****e@gmail.com"
        >>> mask_email("john.doe@gmail.com", mask_username=False)
        "john.doe@g****l.com"
    """
    if not email:
        return ""
    
    match = re.search(r'<([^>]+)>', email)
    if match:
        email = match.group(1)
    
    email = email.strip()
    
    if '@' not in email:
        return email
    
    username, domain = email.split('@', 1)
    
    if mask_username:
        if len(username) <= 2:
            masked_username = username[0] + '*' * (len(username) - 1) if username else ''
        else:
            masked_username = username[0] + '*' * (len(username) - 2) + username[-1]
    else:
        masked_username = username
    
    if mask_domain:
        domain_parts = domain.split('.')
        if len(domain_parts) >= 2:
            main_domain = domain_parts[0]
            tld = '.'.join(domain_parts[1:])
            if len(main_domain) <= 2:
                masked_main = main_domain[0] + '*' * (len(main_domain) - 1) if main_domain else ''
            else:
                masked_main = main_domain[0] + '*' * (len(main_domain) - 2) + main_domain[-1]
            masked_domain = f"{masked_main}.{tld}"
        else:
            masked_domain = domain[0] + '*' * (len(domain) - 1) if domain else ''
    else:
        masked_domain = domain
    
    return f"{masked_username}@{masked_domain}"


def mask_sender(sender: str) -> str:
    """
    Mask the sender email and display name for logging.
    
    Examples:
        >>> mask_sender("John Doe <john.doe@gmail.com>")
        "J***e <j****e@gmail.com>"
        >>> mask_sender("chsong.tto <c************o@gmail.com>")
        "c*****o <c************o@gmail.com>"
    """
    if not sender:
        return ""
    
    # Check if it's "Name <email>" format
    match = re.match(r'^([^<]+)\s*<([^>]+)>$', sender)
    if match:
        display_name = match.group(1).strip()
        email = match.group(2)
        masked_email = mask_email(email, mask_username=True, mask_domain=False)
        
        # Mask the display name if it contains a dot (likely a real name)
        # or if it's an email-like string
        if '.' in display_name or '@' in display_name or len(display_name) > 8:
            if len(display_name) <= 2:
                masked_display = display_name[0] + '*' * (len(display_name) - 1) if display_name else ''
            else:
                masked_display = display_name[0] + '*' * (len(display_name) - 2) + display_name[-1]
        else:
            masked_display = display_name
        
        return f"{masked_display} <{masked_email}>"
    else:
        return mask_email(sender, mask_username=True, mask_domain=False)


def mask_email_addresses(text: str) -> str:
    """Mask all email addresses in a text string."""
    if not text:
        return text
    
    email_pattern = r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}'
    
    def replace_email(match):
        email = match.group(0)
        return mask_email(email, mask_username=True, mask_domain=False)
    
    return re.sub(email_pattern, replace_email, text)


def mask_phone_number(text: str) -> str:
    """Mask phone numbers in text."""
    if not text:
        return text
    
    patterns = [
        r'\d{3}[-.]?\d{3}[-.]?\d{4}',
        r'\(\d{3}\)\s*\d{3}[-.]?\d{4}',
        r'\+\d{1,3}\s*\d{3}[-.]?\d{3}[-.]?\d{4}',
    ]
    
    for pattern in patterns:
        text = re.sub(pattern, '***-***-****', text)
    
    return text


def mask_card_number(text: str) -> str:
    """Mask credit card numbers in text."""
    if not text:
        return text
    
    pattern = r'\b\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}\b'
    text = re.sub(pattern, '****-****-****-****', text)
    
    pattern = r'[Cc]ard[:\s]+[Ee]nding[:\s]+(\d{4})'
    text = re.sub(pattern, 'Card Ending: ****', text)
    
    return text


def sanitize_for_logs(text: str, mask_pii: bool = True) -> str:
    """Sanitize text for logging by masking PII."""
    if not text:
        return text
    
    if mask_pii:
        text = mask_email_addresses(text)
        text = mask_phone_number(text)
        text = mask_card_number(text)
    
    return text[:1000] if len(text) > 1000 else text


# ─── GMAIL ACTION HELPERS ──────────────────────────────────────────────────

def mark_email_read(imap_client, msg_id: int, msg=None, item=None) -> bool:
    """
    Mark a Gmail message as read using IMAP client.
    
    Args:
        imap_client: GmailIMAPClient instance, or a _SingleAccountView
            wrapping one (see gmail/account_manager.py)
        msg_id: Message ID (int)
        msg: Optional - the actual email.message.Message being marked
            read. When the underlying client is a _SingleAccountView, this
            lets UnifiedTracker also record the email's real received date
            (from its Date header) alongside the processed timestamp - see
            _SingleAccountView.mark_as_read()/UnifiedTracker.
            Safe to omit; safe to pass even when the underlying client is
            a raw GmailIMAPClient that doesn't accept it (falls back to
            the plain call below rather than raising).
        item: Optional - the classified item (adds its category to the safety
            check). Pass msg and/or item: with neither, the call is refused
            (fails closed) because there is nothing to verify.
    
    Returns:
        bool: True if successful, False otherwise
    """
    if not imap_client or not msg_id:
        return False

    # 🛡️ Last line of defence at the single choke point every mark-read goes
    # through (unimportant.py, generate.py receipts, download.py, ...): never
    # mark government / health / identity / sensitive mail as read, regardless
    # of how we got here. See gmail/safety.py. FAILS CLOSED: if the check can't
    # run, or no message context was supplied, the message stays unread.
    from .safety import mark_read_block_reason
    block = mark_read_block_reason(msg=msg, item=item)
    if block:
        logger.warning(f"🛡️ Refusing to mark {str(msg_id)[:10]}... as read: {block}")
        return False

    try:
        if msg is not None:
            try:
                return imap_client.mark_as_read(msg_id, msg=msg)
            except TypeError:
                # Underlying client doesn't accept a msg kwarg (e.g. a raw
                # GmailIMAPClient rather than a _SingleAccountView) - this
                # helper is used with both, so fall back rather than raise.
                pass
        # Use IMAP client's mark_as_read method
        return imap_client.mark_as_read(msg_id)
    except Exception as e:
        logger.warning(f"Failed to mark {msg_id} as read: {e}")
        return False


def mark_email_unread(imap_client, msg_id: int) -> bool:
    """
    Mark a Gmail message as unread using IMAP client.
    
    Args:
        imap_client: GmailIMAPClient instance
        msg_id: Message ID (int)
    
    Returns:
        bool: True if successful, False otherwise
    """
    if not imap_client or not msg_id:
        return False
    
    try:
        return imap_client.mark_as_unread(msg_id)
    except Exception as e:
        logger.warning(f"Failed to mark {msg_id} as unread: {e}")
        return False


def delete_email(imap_client, msg_id: int) -> bool:
    """
    Delete a Gmail message using IMAP client.
    
    Args:
        imap_client: GmailIMAPClient instance
        msg_id: Message ID (int)
    
    Returns:
        bool: True if successful, False otherwise
    """
    if not imap_client or not msg_id:
        return False
    
    try:
        return imap_client.delete_message(msg_id)
    except Exception as e:
        logger.warning(f"Failed to delete {msg_id}: {e}")
        return False


def move_email_to_folder(imap_client, msg_id: int, folder: str) -> bool:
    """
    Move a Gmail message to a different folder using IMAP client.
    
    Args:
        imap_client: GmailIMAPClient instance
        msg_id: Message ID (int)
        folder: Destination folder name
    
    Returns:
        bool: True if successful, False otherwise
    """
    if not imap_client or not msg_id:
        return False
    
    try:
        return imap_client.move_to_folder(msg_id, folder)
    except Exception as e:
        logger.warning(f"Failed to move {msg_id} to {folder}: {e}")
        return False
    

def download_attachments(service, msg_id: str, download_dir: str = None) -> List[str]:
    """
    Download attachments from a Gmail message using Gmail API service.
    
    Args:
        service: Gmail API service
        msg_id: Message ID
        download_dir: Directory to save attachments (optional)
    
    Returns:
        List of downloaded file paths
    """
    if not service or not msg_id:
        return []
    
    if download_dir is None:
        download_dir = Path.home() / ".gmail_agent" / "downloads"
    
    download_path = Path(download_dir)
    download_path.mkdir(parents=True, exist_ok=True)
    
    downloaded = []
    
    try:
        msg = service.users().messages().get(userId='me', id=msg_id).execute()
        payload = msg.get('payload', {})
        
        parts = payload.get('parts', [])
        for part in parts:
            filename = part.get('filename')
            if filename and part.get('body', {}).get('attachmentId'):
                attachment_id = part['body']['attachmentId']
                attachment = service.users().messages().attachments().get(
                    userId='me',
                    messageId=msg_id,
                    id=attachment_id
                ).execute()
                
                data = attachment.get('data')
                if data:
                    file_data = base64.urlsafe_b64decode(data)
                    filepath = download_path / filename
                    
                    counter = 1
                    while filepath.exists():
                        stem = filepath.stem
                        suffix = filepath.suffix
                        filepath = download_path / f"{stem}_{counter}{suffix}"
                        counter += 1
                    
                    with open(filepath, 'wb') as f:
                        f.write(file_data)
                    
                    downloaded.append(str(filepath))
                    logger.info(f"📎 Downloaded: {filepath.name}")
        
        return downloaded
        
    except Exception as e:
        logger.error(f"Error downloading attachments for {msg_id}: {e}")
        return []