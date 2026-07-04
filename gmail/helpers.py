# ai_agent/gmail/helpers.py
"""Helper functions for Gmail processing."""

import json
import re
import logging
from typing import Dict, Optional, List, Any, Union  # ✅ Add Dict import

logger = logging.getLogger(__name__)


def get_header(msg: Dict, header_name: str) -> str:
    """Extract a header from a Gmail message."""
    try:
        headers = msg.get('payload', {}).get('headers', [])
        for h in headers:
            if h.get('name', '').lower() == header_name.lower():
                return h.get('value', '')
    except Exception:
        pass
    return ""


def get_email_body(msg: Dict, max_chars: int = 2000) -> str:
    """Extract email body from a Gmail message."""
    try:
        payload = msg.get('payload', {})
        body = ""
        
        # Try to get body from payload
        if 'body' in payload and 'data' in payload['body']:
            import base64
            data = payload['body']['data']
            body = base64.urlsafe_b64decode(data).decode('utf-8', errors='ignore')
        
        # If no body, try parts
        if not body and 'parts' in payload:
            for part in payload['parts']:
                if part.get('mimeType') == 'text/plain':
                    if 'data' in part.get('body', {}):
                        import base64
                        data = part['body']['data']
                        body = base64.urlsafe_b64decode(data).decode('utf-8', errors='ignore')
                        break
        
        # Truncate
        if len(body) > max_chars:
            body = body[:max_chars] + "..."
        
        return body
    except Exception as e:
        logger.debug(f"Error extracting body: {e}")
        return ""


def has_attachment(msg: Dict) -> bool:
    """Check if a Gmail message has attachments."""
    try:
        payload = msg.get('payload', {})
        if 'parts' in payload:
            for part in payload['parts']:
                if part.get('filename'):
                    return True
        return False
    except Exception:
        return False


def _normalize_table_body(body: str) -> str:
    """Normalize table body content."""
    # Remove excessive whitespace
    body = re.sub(r'\s+', ' ', body)
    return body.strip()


def parse_json_response(response: str) -> Dict:
    """Parse JSON from LLM response, handling markdown code blocks."""
    # Remove markdown code blocks
    response = re.sub(r'```json\s*', '', response)
    response = re.sub(r'```\s*', '', response)
    
    try:
        return json.loads(response)
    except json.JSONDecodeError:
        # Try to find JSON in the response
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
    """
    Extract transaction details using LLM.
    LLM only extracts, does NOT decide action.
    """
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
    # Look for "towards [VENDOR]" pattern
    match = re.search(r'towards\s+([A-Z][A-Za-z0-9\-\& ]+?)(?:\s+on\s|\.|$)', text, re.IGNORECASE)
    if match:
        return match.group(1).strip()
    
    # Look for "at [VENDOR]" pattern
    match = re.search(r'at\s+([A-Z][A-Za-z0-9\-\& ]+?)(?:\s+on\s|\.|$)', text, re.IGNORECASE)
    if match:
        return match.group(1).strip()
    
    return None


def mark_email_read(service, msg_id: str) -> bool:
    """Mark a Gmail message as read."""
    if not service or not msg_id:
        return False
    
    try:
        service.users().messages().modify(
            userId='me',
            id=msg_id,
            body={'removeLabelIds': ['UNREAD']}
        ).execute()
        return True
    except Exception as e:
        logger.warning(f"Failed to mark {msg_id} as read: {e}")
        return False
    

def download_attachments(service, msg_id: str, download_dir: str = None) -> List[str]:
    """
    Download attachments from a Gmail message.
    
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
        # Get message
        msg = service.users().messages().get(userId='me', id=msg_id).execute()
        payload = msg.get('payload', {})
        
        # Check for attachments in parts
        parts = payload.get('parts', [])
        for part in parts:
            filename = part.get('filename')
            if filename and part.get('body', {}).get('attachmentId'):
                # Download attachment
                attachment_id = part['body']['attachmentId']
                attachment = service.users().messages().attachments().get(
                    userId='me',
                    messageId=msg_id,
                    id=attachment_id
                ).execute()
                
                # Decode and save
                data = attachment.get('data')
                if data:
                    file_data = base64.urlsafe_b64decode(data)
                    filepath = download_path / filename
                    
                    # Handle duplicate filenames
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