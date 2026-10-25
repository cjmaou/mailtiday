from __future__ import annotations
# gmail/log_filter.py
"""Global logging filter to mask personal data in all log messages."""

import re
import logging
from typing import List, Tuple


class PrivacyLogFilter(logging.Filter):
    """Filter that masks personal data in log messages."""
    
    def __init__(self):
        # Compile patterns for performance
        self.patterns: List[Tuple[re.Pattern, str]] = []
        
        # Email patterns
        self.patterns.append((
            re.compile(r'[\w.+-]+@[\w.-]+'),
            '[EMAIL]'
        ))
        
        # Email with angle brackets: <user@domain.com>
        self.patterns.append((
            re.compile(r'<[\w.+-]+@[\w.-]+>'),
            '<[EMAIL]>'
        ))
        
        # Gmail address with asterisks (already partially masked)
        # Keep as is, don't double-mask
        
        # Phone numbers (US format)
        self.patterns.append((
            re.compile(r'\b\d{3}[-.]?\d{3}[-.]?\d{4}\b'),
            '[PHONE]'
        ))
        
        # Credit card numbers (simple patterns)
        self.patterns.append((
            re.compile(r'\b(?:\d{4}[- ]?){3}\d{4}\b'),
            '[CARD]'
        ))
        
        # IP addresses
        self.patterns.append((
            re.compile(r'\b(?:\d{1,3}\.){3}\d{1,3}\b'),
            '[IP]'
        ))
        
        # API keys / tokens (common patterns)
        self.patterns.append((
            re.compile(r'(?:key|token|secret|password)[=:]\s*[A-Za-z0-9_\-]{8,}'),
            '[REDACTED]'
        ))
    
    def mask_text(self, text: str) -> str:
        """Apply all masking patterns to text."""
        if not text:
            return text
        result = text
        for pattern, replacement in self.patterns:
            result = pattern.sub(replacement, result)
        return result
    
    def filter(self, record: logging.LogRecord) -> bool:
        """Filter log record and mask sensitive data."""
        # Mask the message
        if record.msg:
            record.msg = self.mask_text(str(record.msg))
        
        # Mask args if present (for formatted logs)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {k: self.mask_text(str(v)) for k, v in record.args.items()}
            elif isinstance(record.args, (list, tuple)):
                record.args = tuple(self.mask_text(str(arg)) for arg in record.args)
        
        return True


# ─── Install the filter globally ──────────────────────────────────────────

def install_privacy_filter():
    """Install the privacy filter on the root logger."""
    root_logger = logging.getLogger()
    privacy_filter = PrivacyLogFilter()
    
    # Remove any existing privacy filters to avoid duplicates
    for handler in root_logger.handlers:
        for f in handler.filters:
            if isinstance(f, PrivacyLogFilter):
                handler.removeFilter(f)
        handler.addFilter(privacy_filter)
    
    # Also add to the root logger itself
    for f in root_logger.filters:
        if isinstance(f, PrivacyLogFilter):
            root_logger.removeFilter(f)
    root_logger.addFilter(privacy_filter)
    
    logger = logging.getLogger(__name__)
    logger.info("🔒 Privacy log filter installed - personal data will be masked in logs")


# ─── Convenience function ──────────────────────────────────────────────────

def get_masked_email(email: str) -> str:
    """Quickly mask a single email address."""
    if not email:
        return "unknown"
    parts = email.split('@')
    if len(parts) == 2:
        local, domain = parts
        if len(local) <= 2:
            masked_local = local
        else:
            masked_local = local[:2] + '*' * (len(local) - 2)
        return f"{masked_local}@{domain}"
    return email[:2] + '*' * (len(email) - 2) if len(email) > 2 else email
