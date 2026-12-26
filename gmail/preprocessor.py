from __future__ import annotations
# gmail_agent/gmail/preprocessor.py

import re
import html
from email.message import Message

# 1. Flexible regex for visual markers across variants (English, Spanish, French, etc.)
_VISUAL_FWD_MARKERS = re.compile(
    r'(?:-{3,}\s*(?:Forwarded|Original|Transféré|Reenviado)\s*(?:message|mensaje)?\s*-{3,})|'
    r'(?:Begin\s+forwarded\s+message:)', 
    re.IGNORECASE
)

# 2. Structural header markers inside text body (captures structural block copies)
_INNER_HEADER_BLOCK = re.compile(
    r'(?:From|De|Von):\s*.+?\n(?:To|A|An):\s*.+?\n(?:Subject|Asunto|Betreff):',
    re.IGNORECASE
)

# 3. Standard routing hops that dictate a multi-party envelope transfer
_ROUTING_FWD_HEADERS = [
    "X-Forwarded-To:",
    "X-Forwarded-For:",
    "X-Forwarded-Encrypted:",
    "Delivered-To:"
]

def preprocess_message(msg, subject: str = "", *args, **kwargs) -> dict:
    """
    Future-proof preprocessor that matches the complete original dict interface
    while providing enhanced entity sanitization and multi-lingual forwarding detection.
    """
    is_forwarded = False
    sender = ""
    date = ""
    attachments = []
    
    # 1. Extract values if msg is a structured Email Message object
    if hasattr(msg, 'is_multipart'):
        if 'from' in msg:
            sender = str(msg['from'])
        if 'subject' in msg:
            subject = str(msg['subject'])
        if 'date' in msg:
            date = str(msg['date'])
            
        # Extract body text from multi-part layers
        if msg.is_multipart():
            parts = []
            for part in msg.walk():
                content_type = part.get_content_type()
                content_disp = str(part.get('Content-Disposition'))
                
                # Check for attachments to pass downstream
                if 'attachment' in content_disp:
                    filename = part.get_filename()
                    if filename:
                        attachments.append(filename)
                    continue
                    
                if content_type == 'text/plain':
                    payload = part.get_payload(decode=True)
                    parts.append(payload.decode(errors='ignore') if isinstance(payload, bytes) else str(payload))
            cleaned_body = "\n".join(parts) if parts else str(msg)
        else:
            payload = msg.get_payload(decode=True)
            cleaned_body = payload.decode(errors='ignore') if isinstance(payload, bytes) else str(payload)
    else:
        # 2. Handle standard string pipeline fallback
        cleaned_body = str(msg)

    # classify.py has already decoded headers and extracted/normalized the body.
    if kwargs.get("raw_sender") is not None:
        sender = kwargs["raw_sender"]
    if kwargs.get("raw_subject") is not None:
        subject = kwargs["raw_subject"]
    if kwargs.get("raw_body") is not None:
        cleaned_body = kwargs["raw_body"]

    # Layer A: Check explicit forward markers in Subject line
    if any(prefix in subject.upper() for prefix in ["FWD:", "FW:", "FORWARD:", "TR:", "RV:"]):
        is_forwarded = True

    # Layer B: Scan for systemic, protocol-level forwarding headers (highly resilient)
    if not is_forwarded:
        fwd_header_count = sum(1 for h in _ROUTING_FWD_HEADERS if h.lower() in cleaned_body.lower())
        if fwd_header_count >= 2:
            is_forwarded = True

    # Layer C: Look for visual divider signatures (handles multi-lingual variations)
    if _VISUAL_FWD_MARKERS.search(cleaned_body):
        is_forwarded = True

    # Layer D: Look for embedded inline block metadata (From/To/Subject clumped together)
    if _INNER_HEADER_BLOCK.search(cleaned_body):
        is_forwarded = True

    # Layer E: Preserve structural MIME text. Multipart extraction above already
    # supplies the plain-text body; never truncate at a `--` separator because
    # it can occur as ordinary content inside a message.
    if "Content-Type: text/plain" in cleaned_body:
        parts = cleaned_body.split("Content-Type: text/plain;")
        if len(parts) > 1:
            sub_part = parts[1].split("--")[0]
            cleaned_body = re.sub(r'Content-Transfer-Encoding:.*?\n', '', sub_part, flags=re.IGNORECASE).strip()
            is_forwarded = True

    # --- FINAL SANITIZATION PASS ---
    # Strip residual encoding meta markers if present
    cleaned_body = re.sub(r'(?:charset|Content-Type|Content-Transfer-Encoding)\s*=\s*["\']?[\w-]+["\']?', '', cleaned_body, flags=re.IGNORECASE)
    
    # Iterative decoding to permanently resolve double or triple escaped HTML entities
    previous_body = ""
    while previous_body != cleaned_body:
        previous_body = cleaned_body
        cleaned_body = html.unescape(cleaned_body)
    
    # Clean up lingering non-breaking spaces, zero-width joins, and normalize non-breaking hyphens
    cleaned_body = cleaned_body.replace("\xa0", " ").replace("\u200c", "")
    cleaned_body = cleaned_body.replace("&#8209;", "-").replace("‑", "-")
        
    # Standardize spaces and collapse excessive block returns
    cleaned_body = re.sub(r'\n\s*\n', '\n\n', cleaned_body)
    cleaned_body = cleaned_body.strip()

    # Complete 6-key original dict contract
    return {
        "is_forwarded": is_forwarded,
        "body": cleaned_body,
        "sender": sender,
        "subject": subject,
        "date": date,
        "attachments": attachments
    }

# Alias to resolve the name matching discrepancy
preprocess_email = preprocess_message