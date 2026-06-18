# ai_agent/gmail/preprocessor.py
"""
Email pre-processor: normalises raw Gmail messages before classification.

Handles:
  - Plain emails          → pass through unchanged
  - Forwarded emails      → extract real sender, subject, date, body
  - Fwd:/FW: subjects     → strip prefix, recover inner subject
  - Quoted reply chains   → strip > prefixes from body

Output is always a normalised EmailData dict so downstream nodes
(classify, pattern cache) always see clean, consistent fields.
"""

import re
import logging
from typing import Dict, Optional

logger = logging.getLogger(__name__)

# ── Forward detection patterns ─────────────────────────────────────────────────

# Header block markers (most reliable)
_FWD_HEADER_PATTERNS = [
    # Gmail: "---------- Forwarded message ---------"
    re.compile(r'-{3,}\s*Forwarded message\s*-{3,}', re.IGNORECASE),
    # Outlook: "-----Original Message-----"
    re.compile(r'-{3,}\s*Original Message\s*-{3,}', re.IGNORECASE),
    # Apple Mail / generic
    re.compile(r'Begin forwarded message:', re.IGNORECASE),
    # Outlook web
    re.compile(r'From:.*Sent:.*To:.*Subject:', re.IGNORECASE | re.DOTALL),
]

# Field extractors inside a forward block
_FIELD_FROM    = re.compile(r'^From:\s*(.+)', re.IGNORECASE | re.MULTILINE)
_FIELD_SUBJECT = re.compile(r'^Subject:\s*(.+)', re.IGNORECASE | re.MULTILINE)
_FIELD_DATE    = re.compile(r'^Date:\s*(.+)', re.IGNORECASE | re.MULTILINE)
_FIELD_TO      = re.compile(r'^To:\s*(.+)', re.IGNORECASE | re.MULTILINE)

# Fwd/FW subject prefix
_FWD_SUBJECT   = re.compile(r'^(?:fwd?|fw)\s*:\s*', re.IGNORECASE)

# Quoted reply lines ("> text")
_QUOTED_LINE   = re.compile(r'^>+\s?', re.MULTILINE)

# Email address extractor
_EMAIL_ADDR    = re.compile(r'[\w.+%-]+@[\w.-]+\.\w+')


# ── Public API ─────────────────────────────────────────────────────────────────

def preprocess_email(msg: Dict, raw_subject: str, raw_sender: str, raw_body: str) -> Dict:
    """
    Normalise a raw Gmail message into clean EmailData.

    Args:
        msg:          raw Gmail message dict (for metadata)
        raw_subject:  From header
        raw_sender:   Subject header
        raw_body:     decoded plain-text body

    Returns:
        EmailData dict with keys:
            sender          — effective sender (forwarded original or envelope)
            subject         — effective subject (stripped of Fwd: prefix)
            body            — cleaned body (forward block removed or full body)
            date            — date string if extractable, else ""
            is_forwarded    — bool
            original_sender — envelope sender (who actually forwarded it)
            original_subject— envelope subject before stripping
    """
    result = {
        "sender":           raw_sender,
        "subject":          raw_subject,
        "body":             raw_body,
        "date":             "",
        "is_forwarded":     False,
        "original_sender":  raw_sender,
        "original_subject": raw_subject,
    }

    # ── Step 1: detect forward header block in body ──────────────────────────
    fwd_block_start, fwd_block = _find_forward_block(raw_body)

    if fwd_block is not None:
        result["is_forwarded"] = True
        logger.info("📨 Forward block detected — extracting inner fields")

        inner_sender  = _extract_field(_FIELD_FROM,    fwd_block)
        inner_subject = _extract_field(_FIELD_SUBJECT, fwd_block)
        inner_date    = _extract_field(_FIELD_DATE,    fwd_block)

        if inner_sender:
            result["sender"] = inner_sender
        if inner_subject:
            result["subject"] = _strip_fwd_prefix(inner_subject)
        if inner_date:
            result["date"] = inner_date

        # Body = everything after the forward header block
        inner_body = raw_body[fwd_block_start:].strip()
        # Remove the header lines (From/Date/Subject/To) from the top of inner body
        inner_body = _strip_header_lines(inner_body)
        result["body"] = inner_body if inner_body else raw_body

        logger.info(
            f"📨 Forward resolved: sender={result['sender'][:60]} "
            f"subject={result['subject'][:60]}"
        )

    # ── Step 2: Fwd:/FW: subject prefix even without a block ────────────────
    elif _FWD_SUBJECT.match(raw_subject):
        result["is_forwarded"] = True
        result["subject"] = _strip_fwd_prefix(raw_subject)
        logger.info(f"📨 Fwd subject prefix stripped: {raw_subject!r} → {result['subject']!r}")

        # Try to find a From: line anywhere in the body (loose match)
        loose_sender = _extract_field(_FIELD_FROM, raw_body)
        if loose_sender:
            result["sender"] = loose_sender
            logger.info(f"📨 Loose From: found in body: {loose_sender[:60]}")

    # ── Step 3: strip quoted reply lines from body ───────────────────────────
    result["body"] = _strip_quoted_lines(result["body"])

    return result


def extract_sender_email(sender_str: str) -> str:
    """
    Return just the email address from a sender string.
    'John Doe <john@example.com>' → 'john@example.com'
    'john@example.com' → 'john@example.com'
    """
    m = _EMAIL_ADDR.search(sender_str)
    return m.group().lower() if m else sender_str.lower().strip()


# ── Private helpers ────────────────────────────────────────────────────────────

def _find_forward_block(body: str):
    """
    Search for a forward header marker in the body.
    Returns (position_after_marker, text_from_marker) or (0, None).
    """
    for pattern in _FWD_HEADER_PATTERNS:
        m = pattern.search(body)
        if m:
            return m.end(), body[m.end():]
    return 0, None


def _extract_field(pattern: re.Pattern, text: str) -> str:
    """Extract first match of a header field pattern, stripped."""
    m = pattern.search(text)
    if not m:
        return ""
    value = m.group(1).strip()
    # Remove trailing angle brackets if present: "Name <email>" → keep as-is
    return value


def _strip_fwd_prefix(subject: str) -> str:
    """Remove leading Fwd: / FW: / Re: Fwd: chains."""
    while _FWD_SUBJECT.match(subject):
        subject = _FWD_SUBJECT.sub("", subject).strip()
    return subject


def _strip_header_lines(text: str) -> str:
    """
    Remove the From/Date/Subject/To header lines that appear at the
    top of a forwarded block body before the actual message content.
    """
    header_line = re.compile(
        r'^(?:From|Date|Subject|To|Cc|Bcc|Sent|Reply-To):\s*.+$',
        re.IGNORECASE | re.MULTILINE
    )
    # Only strip leading header lines, not ones embedded in the body
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        if header_line.match(lines[i]) or lines[i].strip() == "":
            i += 1
        else:
            break
    return "\n".join(lines[i:]).strip()


def _strip_quoted_lines(body: str) -> str:
    """Remove > quoted reply lines from body."""
    cleaned = _QUOTED_LINE.sub("", body)
    # Collapse runs of blank lines left behind
    cleaned = re.sub(r'\n{3,}', '\n\n', cleaned)
    return cleaned.strip()
