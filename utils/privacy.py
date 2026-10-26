from __future__ import annotations
# utils/privacy.py
"""Privacy masking utilities."""
import os
import re
import logging
from typing import List, Tuple, Any, Dict, Optional, Union
# Load the custom mask name from environment variables (config.env)
CUSTOM_NAME = os.getenv("CUSTOM_MASK_NAME", "John Smith").strip()
logger = logging.getLogger(__name__)


def mask_email_preserve_pattern(email: str) -> str:
    """
    Mask email while preserving readability.
    john.smith@gmail.com -> j****.s****@gmail.com
    jane_doe@company.com -> j****_d**@company.com
    """
    if not email:
        return "unknown"
    
    parts = email.split('@')
    if len(parts) != 2:
        return email[:2] + '*' * (len(email) - 2) if len(email) > 2 else email
    
    local, domain = parts
    
    # Mask local part - keep first character, replace rest with *
    if len(local) <= 2:
        masked_local = local
    else:
        masked_local = local[0] + '*' * (len(local) - 1)
    
    # Keep domain as-is (or partially mask if needed)
    # For common domains, keep full domain
    common_domains = ['gmail.com', 'yahoo.com', 'hotmail.com', 'outlook.com', 
                      'icloud.com', 'me.com', 'mac.com', 'aol.com', 'protonmail.com']
    
    domain_parts = domain.split('.')
    if len(domain_parts) >= 2:
        domain_name = '.'.join(domain_parts[-2:])
        if domain_name in common_domains:
            masked_domain = domain
        else:
            # For custom domains, keep the domain name but mask subdomain if present
            if len(domain_parts) > 2:
                # Keep subdomain first char, mask rest
                subdomain = domain_parts[0]
                masked_subdomain = subdomain[0] + '*' * (len(subdomain) - 1) if len(subdomain) > 1 else subdomain
                masked_domain = f"{masked_subdomain}.{'.'.join(domain_parts[1:])}"
            else:
                # Keep domain name, mask TLD if it's not common
                if len(domain_parts[0]) > 3:
                    masked_domain = domain_parts[0][:2] + '*' * (len(domain_parts[0]) - 2) + '.' + domain_parts[1]
                else:
                    masked_domain = domain
    else:
        masked_domain = domain
    
    return f"{masked_local}@{masked_domain}"


def mask_phone_show_last4(phone: str) -> str:
    """Mask phone number, show last 4 digits."""
    if not phone:
        return "unknown"
    
    digits = re.sub(r'\D', '', phone)
    if len(digits) < 4:
        return phone
    
    last4 = digits[-4:]
    # Replace all digits except last 4 with *
    return re.sub(r'\d', '*', phone[:-4]) + last4 if len(phone) > 4 else phone


def mask_credit_card_show_last4(card: str) -> str:
    """Mask credit card number, show last 4 digits."""
    if not card:
        return "unknown"
    
    digits = re.sub(r'\D', '', card)
    if len(digits) < 4:
        return card
    
    last4 = digits[-4:]
    # Replace all digits except last 4 with *
    return re.sub(r'\d', '*', card[:-4]) + last4 if len(card) > 4 else card



def mask_with_presidio(text: str) -> str:
    """Mask text using regex (Presidio optional)."""
    if not text:
        return text
    
    # ✅ Dynamically mask custom name loaded from config.env (case-insensitive)
    if CUSTOM_NAME:
        # Escape any special regex characters in the custom name just in case
        escaped_name = re.escape(CUSTOM_NAME)
        # Also handle standard spaces vs no spaces variations if applicable
        text = re.sub(rf'\b{escaped_name}\b', 'Jxxn Sxxh', text, flags=re.IGNORECASE)
        
        # If it contains spaces, also handle the squashed word version (e.g., "JohnSmith")
        if " " in CUSTOM_NAME:
            squashed_name = re.escape(CUSTOM_NAME.replace(" ", ""))
            text = re.sub(rf'\b{squashed_name}\b', 'JxxnSxxh', text, flags=re.IGNORECASE)
    
    # Mask emails with partial masking
    text = re.sub(
        r'[\w.+-]+@[\w.-]+\.\w+', 
        lambda m: mask_email_preserve_pattern(m.group()), 
        text
    )
    
    # Mask credit cards - show last 4
    text = re.sub(
        r'\b(?:\d{4}[-.\s]?){3}\d{4}\b',
        lambda m: mask_credit_card_show_last4(m.group()),
        text
    )
    
    # Mask phone numbers - show last 4
    text = re.sub(
        r'\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}',
        lambda m: mask_phone_show_last4(m.group()),
        text
    )
    
    return text




def mask_sender(sender: str) -> str:
    """Mask sender email/name."""
    if not sender:
        return "unknown"
    return mask_with_presidio(sender)


def mask_subject(subject: str, max_len: int = 40) -> str:
    """Mask subject for privacy."""
    if not subject:
        return "No Subject"
    if len(subject) <= max_len:
        return subject
    return subject[:max_len] + "..."


def mask_body(body: str, max_chars: int = 300) -> str:
    """Mask body content for logging."""
    if not body:
        return ""
    masked = mask_with_presidio(body)
    if len(masked) > max_chars:
        masked = masked[:max_chars] + "..."
    return masked


def mask_sensitive_data(data: Any) -> Any:
    """Recursively mask sensitive data."""
    if isinstance(data, dict):
        result = {}
        for k, v in data.items():
            key_lower = k.lower()
            if key_lower in ['email', 'sender', 'from', 'to', 'cc', 'bcc']:
                result[k] = mask_sender(str(v)) if v else v
            elif key_lower == 'subject':
                result[k] = mask_subject(str(v)) if v else v
            elif key_lower in ['body', 'content', 'message']:
                result[k] = mask_body(str(v)) if v else v
            else:
                result[k] = mask_sensitive_data(v)
        return result
    elif isinstance(data, list):
        return [mask_sensitive_data(v) for v in data]
    elif isinstance(data, str):
        return mask_with_presidio(data)
    else:
        return data


def sanitize_for_logs(text: str, max_length: int = 200) -> str:
    """Sanitize text for logging."""
    if not text:
        return ""
    
    text = mask_with_presidio(text)
    
    if len(text) > max_length:
        text = text[:max_length] + "..."
    return text


# ─── Logging Filter ──────────────────────────────────────────────────────

class PrivacyLogFilter(logging.Filter):
    """Filter that masks personal data in log messages."""
    
    def filter(self, record: logging.LogRecord) -> bool:
        """Filter log record and mask sensitive data."""
        if not record.msg:
            return True
        
        # Mask the message
        record.msg = mask_with_presidio(str(record.msg))
        
        # Mask args if present
        if record.args:
            if isinstance(record.args, dict):
                record.args = {k: mask_with_presidio(str(v)) for k, v in record.args.items()}
            elif isinstance(record.args, (list, tuple)):
                record.args = tuple(mask_with_presidio(str(arg)) for arg in record.args)
        
        return True


# ─── Install the filter globally ──────────────────────────────────────────

def install_privacy_filter():
    """Install the privacy filter on the root logger."""
    root_logger = logging.getLogger()
    privacy_filter = PrivacyLogFilter()
    
    # Remove any existing privacy filters
    for handler in root_logger.handlers:
        for f in handler.filters:
            if isinstance(f, PrivacyLogFilter):
                handler.removeFilter(f)
        handler.addFilter(privacy_filter)
    
    for f in root_logger.filters:
        if isinstance(f, PrivacyLogFilter):
            root_logger.removeFilter(f)
    root_logger.addFilter(privacy_filter)
    
    logger = logging.getLogger(__name__)
    logger.info("🔒 Privacy log filter installed")


# ─── Aliases ──────────────────────────────────────────────────────────────────

def mask_email(email: str) -> str:
    """Alias for mask_email_preserve_pattern."""
    return mask_email_preserve_pattern(email)


def mask_phone(phone: str) -> str:
    """Alias for mask_phone_show_last4."""
    return mask_phone_show_last4(phone)


def mask_credit_card(card: str) -> str:
    """Alias for mask_credit_card_show_last4."""
    return mask_credit_card_show_last4(card)


__all__ = [
    'mask_email_preserve_pattern',
    'mask_phone_show_last4',
    'mask_credit_card_show_last4',
    'mask_with_presidio',
    'mask_sender',
    'mask_subject',
    'mask_body',
    'sanitize_for_logs',
    'mask_sensitive_data',
    'PrivacyLogFilter',
    'install_privacy_filter',
    'mask_email',
    'mask_phone',
    'mask_credit_card',
]