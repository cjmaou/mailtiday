# scripts/build_bank_encrypted_assets.py

#!/usr/bin/env python3
"""Build encrypted assets for credit card agent."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from config.settings import get_settings
from cryptography.fernet import Fernet

def main():
    project_root = Path(__file__).parent.parent
    agents_dir = project_root / "agents"
    
    # Get encryption key
    settings = get_settings()
    key = settings.encryption_key
    if not key:
        print("❌ ENCRYPTION_KEY not found")
        sys.exit(1)
    
    cipher = Fernet(key.encode())
    
    # 1. Create bank patterns
    patterns = {
        "rbc": {
            "patterns": [
                r'([A-Z]{3}\s+\d{1,2})\s+([A-Z]{3}\s+\d{1,2})\s+(.+?)\s+\$([\d,]+\.\d{2})',
                r'([A-Z]{3}\s+\d{1,2})([A-Z]{3}\s+\d{1,2})\s+(.+?)\$([\d,]+\.\d{2})'
            ],
            "currency": "CAD"
        },
        "capital_one": {
            "patterns": [
                r'(\w{3}\d{1,2})\s+(\w{3}\d{1,2})\s+(.+?)\s+\$([\d,]+\.\d{2})'
            ],
            "currency": "USD"
        },
        "amex": {
            "patterns": [
                r'(\d{2}/\d{2}/\d{4})\s+(.+?)\s+\$?([\d,]+\.\d{2})'
            ],
            "currency": "CAD"
        },
        "rogers": {
            "patterns": [
                r'(\d{4}-\d{2}-\d{2})\s+(.+?)\s+([\d,]+\.\d{2})'
            ],
            "currency": "CAD"
        }
    }
    
    patterns_enc = cipher.encrypt(json.dumps(patterns).encode())
    (agents_dir / "credit_card_patterns.enc").write_bytes(patterns_enc)
    print(f"✅ Created credit_card_patterns.enc ({len(patterns_enc)} bytes)")
    
    # 2. Create bank prompts
    prompts = {
        "extraction": """Extract credit card transactions from this PDF content.

Filename: {filename}
Content: {content}

Return JSON with transactions array:
{{
  "transactions": [
    {{
      "date": "YYYY-MM-DD",
      "merchant": "Store Name",
      "amount": 27.54,
      "currency": "CAD",
      "is_credit": false,
      "description": "Original description"
    }}
  ]
}}

Return ONLY valid JSON."""
    }
    
    prompts_enc = cipher.encrypt(json.dumps(prompts).encode())
    (agents_dir / "bank_prompt.enc").write_bytes(prompts_enc)
    print(f"✅ Created bank_prompt.enc ({len(prompts_enc)} bytes)")

if __name__ == "__main__":
    main()