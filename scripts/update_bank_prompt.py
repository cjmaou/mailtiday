#!/usr/bin/env python3
import json
import sys
from pathlib import Path

sys.path.insert(0, '/home/john/myrepo/ai_agent')

from config.settings import get_settings
from cryptography.fernet import Fernet

def main():
    settings = get_settings()
    key = settings.encryption_key
    cipher = Fernet(key.encode())

    prompts = {
        "extraction": """You are a financial document parser. Extract credit card transactions from this PDF content.

FILENAME: {filename}
CONTENT:
{content}

INSTRUCTIONS:
1. Look for transaction lines. Each transaction has:
   - A date (format: "Apr 15" or "04/15/2026")
   - A merchant name (UPPERCASE letters)
   - An amount with $ sign

2. Example: "Apr 15 COSTCO WHOLESALE $127.54"

3. Extract each transaction.

4. Return ONLY valid JSON.

Example output:
{"transactions": [{"date": "2026-04-15", "merchant": "COSTCO WHOLESALE", "amount": 127.54, "currency": "CAD", "is_credit": false, "description": "Apr 15 COSTCO WHOLESALE $127.54"}]}

If no transactions, return {"transactions": []}"""
    }

    agents_dir = Path('/home/john/myrepo/ai_agent/agents')
    encrypted = cipher.encrypt(json.dumps(prompts).encode())
    prompt_file = agents_dir / "bank_prompt.enc"
    prompt_file.write_bytes(encrypted)
    print(f"✅ Updated bank_prompt.enc ({len(encrypted)} bytes)")

if __name__ == "__main__":
    main()
