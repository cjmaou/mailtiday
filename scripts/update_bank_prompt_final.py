#!/usr/bin/env python3
# ============================================================
# Script: update_bank_prompt_final.py
# Purpose: Update bank_prompt.enc with working prompt
# ============================================================

print("\n" + "=" * 60)
with open(__file__) as f:
    print(''.join(f.readlines()[:4]), end='')
print("=" * 60 + "\n")

import sys
sys.path.insert(0, '/home/john/myrepo/ai_agent')

import json
import base64
from pathlib import Path
from cryptography.fernet import Fernet
import hashlib

# Read key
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

# Create cipher
try:
    cipher = Fernet(key.encode())
except:
    derived_key = base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest())
    cipher = Fernet(derived_key)

# Working prompt that extracts merchants correctly
prompt_text = """Extract credit card transactions from this PDF. Look for lines with dates and dollar amounts.

Look for patterns like: 04/20/26 STORE NAME $8.46

Return ONLY a JSON object with a key 'transactions' containing an array.

Each transaction object must have: date, merchant, amount.

Example: {"transactions": [{"date": "2026-04-20", "merchant": "COSTCO", "amount": 8.46}]}

If no transactions found, return {"transactions": []}

PDF content:
{content}
"""

prompts = {"extraction": prompt_text}

encrypted = cipher.encrypt(json.dumps(prompts).encode())
prompt_file = Path('/home/john/myrepo/ai_agent/agents/bank_prompt.enc')
prompt_file.write_bytes(encrypted)
print("✅ Updated bank_prompt.enc with working prompt")
