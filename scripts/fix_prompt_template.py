#!/usr/bin/env python3
# ============================================================
# Script: fix_prompt_template.py
# Purpose: Fix prompt template to avoid KeyError
# ============================================================

print("\n" + "=" * 60)
with open(__file__) as f:
    print(''.join(f.readlines()[:4]), end='')
print("=" * 60 + "\n")

import sys
sys.path.insert(0, '/home/john/myrepo/ai_agent')

import os
import json
import base64
from pathlib import Path

# Read key from .env
env_path = Path('/home/john/myrepo/ai_agent/.env')
key = None
with open(env_path, 'r') as f:
    for line in f:
        if line.startswith('ENCRYPTION_KEY='):
            key = line.split('=', 1)[1].strip().strip('"').strip("'")
            break

if not key:
    print("Key not found")
    sys.exit(1)

from cryptography.fernet import Fernet
try:
    cipher = Fernet(key.encode())
except:
    import hashlib
    derived_key = base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest())
    cipher = Fernet(derived_key)

# Simple prompt without any quotes that could be misinterpreted
prompt_text = """Extract credit card transactions from this PDF.

FILENAME: {filename}
CONTENT:
{content}

Look for lines with dates and dollar amounts. Example lines from Amex statements:
04/20/26 STORE NAME $8.46
04/25/26 ANOTHER STORE $85.19

Return a JSON object. Use the key transactions with an array of objects.
Each object must have these keys: date, merchant, amount, currency, is_credit, description.

Example of correct format:
{"transactions": [{"date": "2026-04-20", "merchant": "STORE NAME", "amount": 8.46, "currency": "CAD", "is_credit": false, "description": "04/20/26 STORE NAME $8.46"}]}

If no transactions found, return {"transactions": []}

Do not add any extra text. Return ONLY valid JSON."""

prompts = {"extraction": prompt_text}

encrypted = cipher.encrypt(json.dumps(prompts).encode())
prompt_file = Path('/home/john/myrepo/ai_agent/agents/bank_prompt.enc')
prompt_file.write_bytes(encrypted)
print("✅ Fixed bank_prompt.enc - removed problematic quotes")
