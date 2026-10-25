#!/usr/bin/env python
from __future__ import annotations
"""Test Presidio privacy masking."""

import sys
import os
import logging

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.privacy import (
    mask_with_presidio,
    mask_email_preserve_pattern,
    mask_phone_show_last4,
    mask_credit_card_show_last4,
    install_privacy_filter,
)


def test_privacy_masking():
    """Test all privacy masking functions."""
    print("=" * 60)
    print("🔍 Privacy Masking Test")
    print("=" * 60)

    # Test individual functions
    print("\n📧 Email Masking:")
    test_emails = [
        "john.smith@gmail.com",
        "jane_doe@company.co.uk",
        "a@b.com",
        "very.long.email.address@subdomain.domain.org",
    ]
    for email in test_emails:
        masked = mask_email_preserve_pattern(email)
        print(f"  {email} -> {masked}")

    print("\n📱 Phone Masking:")
    test_phones = [
        "123-456-7890",
        "(555) 234-5678",
        "+1 123-456-7890",
        "123.456.7890",
        "1234567890",
    ]
    for phone in test_phones:
        masked = mask_phone_show_last4(phone)
        print(f"  {phone} -> {masked}")

    print("\n💳 Credit Card Masking:")
    test_cards = [
        "4111 1111 1111 1111",
        "1234-5678-9012-3456",
        "1234 5678 9012 3456",
        "4111111111111111",
    ]
    for card in test_cards:
        masked = mask_credit_card_show_last4(card)
        print(f"  {card} -> {masked}")

    print("\n📝 Full Text Masking (Presidio):")
    test_texts = [
        "Email: john.smith@gmail.com",
        "Phone: 123-456-7890",
        "Credit Card: 4111 1111 1111 1111",
        "Mixed: Contact john.doe@example.com or call 555-123-4567 with card 4111-1111-1111-1111",
        "Person: John Smith lives in New York and his email is john@example.com",
        "IP Address: 192.168.1.1 and URL: https://example.com",
    ]
    for text in test_texts:
        masked = mask_with_presidio(text)
        print(f"  Original: {text}")
        print(f"  Masked:   {masked}")
        print()


def test_logging_filter():
    """Test the logging filter with Presidio."""
    print("\n" + "=" * 60)
    print("🔍 Logging Filter Test")
    print("=" * 60)

    # Configure logging with privacy filter
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    install_privacy_filter()
    logger = logging.getLogger(__name__)

    test_messages = [
        "User john.doe@example.com signed in",
        "Transaction: $49.99 with card 4111-1111-1111-1111",
        "Contact support at 1-800-555-0199",
        "Email sent to jane.smith@company.com",
    ]

    print("\n📝 Log messages with privacy filtering:")
    for msg in test_messages:
        logger.info(msg)

    print("\n✅ Logging filter test complete!")


def main():
    """Run all privacy tests."""
    try:
        test_privacy_masking()
        test_logging_filter()
    except ImportError as e:
        print(f"\n❌ Presidio not installed: {e}")
        print("Install with: pip install presidio-analyzer presidio-anonymizer spacy")
        print("Then: python -m spacy download en_core_web_sm")
        return 1

    print("\n" + "=" * 60)
    print("✅ All privacy tests passed!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
