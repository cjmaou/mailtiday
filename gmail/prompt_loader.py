from __future__ import annotations
# ai_agent/gmail/prompt_loader.py
"""
Prompt loader with default prompts and utilities.
"""

import json
import os
from typing import Dict, List, Optional
from pathlib import Path
from utils.env_loader import load_project_env  # noqa: F401  (side-effect import)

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
TRAVEL_BOOKING, TRAVEL_STATUS, HEALTHCARE, GOVERNMENT_HEALTH, GOVERNMENT_LEGAL,
IDENTITY_CREDIT, WORK_IMPORTANT, WORK_NOTIFICATION, PERSONAL, REFERENCE_ARCHIVE,
SOCIAL_MEDIA, MARKETING, NEWS_DIGESTS, SPAM_LOW_VALUE

SENSITIVE MAIL - NEVER choose READ for these; always KEEP:
- Government mail of any level (federal, provincial/state, municipal), e.g.
  "Government of Alberta <noreply@health.alberta.ca>" -> GOVERNMENT_HEALTH or GOVERNMENT_LEGAL.
- Identity and credit-bureau mail (TransUnion, Equifax, Experian, ID verification,
  identity monitoring), e.g. "TransUnion <transunion@em-tuci.transunion.com>"
  -> IDENTITY_CREDIT. This applies even when the email looks promotional.
- Health mail: patient portals, clinics, labs, pharmacies, health authorities,
  e.g. "MyChart <DoNotReplyConnectCareMyChart@ahs.ca>" -> HEALTHCARE.
- Tax, legal and security notices -> FINANCE_TAX, GOVERNMENT_LEGAL, ACCOUNT_SECURITY.

CONFIDENCE: be honest and conservative. If you are not clearly above 0.85 sure an
email is harmless (newsletter, promotion, social notification), answer KEEP.
A wrongly kept email costs the user one click; a wrongly read one can cost far more.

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


# ─── PRINT .ENC FILE LOCATION AND PROMPTS ──────────────────────────────────

def find_enc_file() -> Optional[str]:
    """Find the .enc file in current or parent directories."""
    current_dir = Path.cwd()
    
    # Check current directory and parent directories
    for parent in [current_dir] + list(current_dir.parents):
        enc_files = list(parent.glob('*.enc'))
        if enc_files:
            # Return the first .enc file found
            return str(enc_files[0])
    
    return None


def print_enc_and_prompts() -> None:
    """Print .enc file location and current prompt contents."""
    
    # Find .enc file
    enc_path = find_enc_file()
    
    # Print .enc location
    print("\n" + "="*80)
    print("🔐 .ENC FILE LOCATION")
    print("="*80)
    if enc_path:
        print(f"✅ Found: {enc_path}")
        print(f"   File size: {os.path.getsize(enc_path)} bytes")
        print(f"   Modified: {os.path.getmtime(enc_path)}")
    else:
        print("❌ No .enc file found in current or parent directories")
        print(f"   Current directory: {Path.cwd()}")
        print("   Using default prompts (built-in)")
    
    # Check if config.env exists (might be decrypted version)
    env_path = None
    current_dir = Path.cwd()
    for parent in [current_dir] + list(current_dir.parents):
        env_file = parent / 'config.env'
        if env_file.exists():
            env_path = str(env_file)
            break
    
    if env_path:
        print(f"\n📄 Associated config.env file: {env_path}")
    else:
        print("\n📄 No associated config.env file found")
    
    # Load from config.env if exists (decrypted content)
    if env_path:
        load_project_env()
        env_prompt = os.getenv('GMAIL_SYSTEM_PROMPT')
        env_examples = os.getenv('GMAIL_EXAMPLES')
        
        if env_prompt:
            print("\n📋 SYSTEM PROMPT (from config.env / decrypted):")
            print("-" * 40)
            print(f"Length: {len(env_prompt)} characters")
            print("\n--- CONTENT ---")
            print(env_prompt)
        else:
            print("\n📋 SYSTEM PROMPT (using default):")
            print("-" * 40)
            print(f"Length: {len(DEFAULT_SYSTEM_PROMPT)} characters")
            print("\n--- CONTENT ---")
            print(DEFAULT_SYSTEM_PROMPT)
        
        if env_examples:
            try:
                examples_data = json.loads(env_examples)
                print("\n\n📚 EXAMPLES (from config.env / decrypted):")
                print("-" * 40)
                print(f"Count: {len(examples_data)}")
                print("\n--- CONTENT ---")
                print(json.dumps(examples_data, indent=2))
            except json.JSONDecodeError:
                print("\n\n📚 EXAMPLES (using default - config.env parse error):")
                print("-" * 40)
                print(f"Count: {len(DEFAULT_EXAMPLES)}")
                print("\n--- CONTENT ---")
                print(json.dumps(DEFAULT_EXAMPLES, indent=2))
        else:
            print("\n\n📚 EXAMPLES (using default):")
            print("-" * 40)
            print(f"Count: {len(DEFAULT_EXAMPLES)}")
            print("\n--- CONTENT ---")
            print(json.dumps(DEFAULT_EXAMPLES, indent=2))
    else:
        # No config.env found, print defaults
        print("\n📋 SYSTEM PROMPT (using default):")
        print("-" * 40)
        print(f"Length: {len(DEFAULT_SYSTEM_PROMPT)} characters")
        print("\n--- CONTENT ---")
        print(DEFAULT_SYSTEM_PROMPT)
        
        print("\n\n📚 EXAMPLES (using default):")
        print("-" * 40)
        print(f"Count: {len(DEFAULT_EXAMPLES)}")
        print("\n--- CONTENT ---")
        print(json.dumps(DEFAULT_EXAMPLES, indent=2))
    
    print("\n" + "="*80)


# ─── MAIN ──────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print_enc_and_prompts()