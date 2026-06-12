import os
import json
import re
from pathlib import Path
from cryptography.fernet import Fernet
import base64

# Read key directly from .env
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

# Ensure key is valid
try:
    cipher = Fernet(key.encode())
except:
    import hashlib
    derived_key = base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest())
    cipher = Fernet(derived_key)

# Prompt without braces that could be interpreted as placeholders
prompt_text = """
You are a financial document parser. Extract credit card transactions from this PDF content.

FILENAME: {filename}
CONTENT:
{content}

Extract each transaction line that contains a date, merchant name, and dollar amount.

Return JSON with this exact structure. Use double braces for the JSON structure to escape them.

Return a JSON object with a key called "transactions" that contains an array of objects.
Each transaction object must have these fields: date, merchant, amount, currency, is_credit, description.

Example format:
{"transactions": [{"date": "2026-04-15", "merchant": "COSTCO", "amount": 127.54, "currency": "CAD", "is_credit": false, "description": "Apr 15 COSTCO $127.54"}]}

If no transactions found, return {"transactions": []}

Do not add any extra text. Return ONLY valid JSON."""

prompts = {"extraction": prompt_text}

encrypted = cipher.encrypt(json.dumps(prompts).encode())
prompt_file = Path('/home/john/myrepo/ai_agent/agents/bank_prompt.enc')
prompt_file.write_bytes(encrypted)
print(f"✅ Fixed bank_prompt.enc")
