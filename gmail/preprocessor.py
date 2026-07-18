# gmail_agent/gmail/preprocessor.py

import re
import html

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

def preprocess_message(raw_body: str, subject: str = "") -> dict:
    """
    Future-proof preprocessor that uses a layered heuristic approach to detect 
    and unpack auto-forwarded or manually forwarded emails.
    """
    cleaned_body = raw_body
    is_forwarded = False
    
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

    # Layer E: Clean and unpack structural Multipart MIME wrappers safely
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

    return {
        "is_forwarded": is_forwarded,
        "body": cleaned_body
    }

# Alias to resolve the name matching discrepancy
preprocess_email = preprocess_message