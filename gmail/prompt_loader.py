# ai_agent/gmail/prompt_loader.py
"""
Prompt loader with default prompts and utilities.
"""

import json
from typing import Dict, List, Optional

# ─── DEFAULT PROMPT (Fallback) ──────────────────────────────────────────────

DEFAULT_SYSTEM_PROMPT = """You are an advanced personal email classification AI.

Your task:
1. Read an email.
2. Classify it into ONE primary category.
3. Decide the default action.
4. Return structured JSON only.

Return ONLY valid JSON:
{
  "category": "CATEGORY_NAME",
  "action": "KEEP | READ | GENERATE | DELETE | ESCALATE",
  "confidence": 0.0-1.0,
  "reason": "short explanation"
}

ACTIONS:
KEEP - Leave unread for user review.
READ - Automatically mark as read.
GENERATE - Extract structured information, then mark as read.
DELETE - Move to spam/trash.
ESCALATE - Notify user immediately and keep unread.

CATEGORIES:
ACCOUNT_SECURITY, URGENT_ACTION_REQUIRED, FINANCE_TRANSACTION,
FINANCE_STATEMENT, FINANCE_BILL_DUE, FINANCE_TAX, FINANCE_INVESTMENT_ALERT,
HOME_SERVICES, STREAMING_SUBSCRIPTIONS, SOFTWARE_SUBSCRIPTIONS,
ORDER_CONFIRMATION, SHIPPING_UPDATE, RETURNS_REFUNDS,
TRAVEL_BOOKING, TRAVEL_STATUS, HEALTHCARE, GOVERNMENT_LEGAL,
WORK_IMPORTANT, WORK_NOTIFICATION, PERSONAL, REFERENCE_ARCHIVE,
SOCIAL_MEDIA, MARKETING, NEWS_DIGESTS, SPAM_LOW_VALUE

Default to KEEP if uncertain."""

DEFAULT_EXAMPLES = [
    {
        "email": {
            "from": "alerts@bank.com",
            "subject": "Purchase alert: $45.20 at CO-OP",
            "body": "Your card ending in 4821 was used for $45.20 at CO-OP"
        },
        "output": {
            "category": "FINANCE_TRANSACTION",
            "action": "GENERATE",
            "confidence": 0.95,
            "reason": "Purchase transaction with amount and merchant"
        }
    },
    {
        "email": {
            "from": "security@github.com",
            "subject": "Password reset requested",
            "body": "Click here to reset your password"
        },
        "output": {
            "category": "ACCOUNT_SECURITY",
            "action": "KEEP",
            "confidence": 0.98,
            "reason": "Security action requires user attention"
        }
    },
    {
        "email": {
            "from": "newsletter@techdaily.com",
            "subject": "Weekly tech news digest",
            "body": "Top stories this week..."
        },
        "output": {
            "category": "NEWS_DIGESTS",
            "action": "READ",
            "confidence": 0.90,
            "reason": "Informational newsletter, no action needed"
        }
    }
]


def get_default_prompt() -> str:
    """Get the default system prompt."""
    return DEFAULT_SYSTEM_PROMPT


def get_default_examples() -> List[Dict]:
    """Get the default few-shot examples."""
    return DEFAULT_EXAMPLES


def load_prompt_from_file(file_path: str) -> str:
    """Load prompt content from file."""
    with open(file_path, 'r', encoding='utf-8') as f:
        return f.read()


def load_examples_from_file(file_path: str) -> List[Dict]:
    """Load examples from JSON file."""
    with open(file_path, 'r', encoding='utf-8') as f:
        return json.load(f)