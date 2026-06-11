#!/usr/bin/env python3
"""Update LLM prompts to include description field."""

import json
import base64
import hashlib
import platform
import uuid
from pathlib import Path
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

def get_machine_id():
    identifiers = [
        platform.node(),
        str(uuid.getnode()),
        platform.machine(),
    ]
    try:
        with open('/etc/machine-id', 'r') as f:
            identifiers.append(f.read().strip())
    except:
        pass
    combined = '|'.join(identifiers)
    return hashlib.sha256(combined.encode()).hexdigest()[:32]

# Updated prompts with description field
prompts = {
    "classification": """You are a classifier for financial emails. Return ONLY valid JSON.

Return JSON with these keys: category, action, vendor, amount, date, card_last4, description

STOCK TRADES (bought/sold shares):
- category="trade_confirmation", action="read", amount=0, vendor=""
- description: brief summary (e.g., "Bought 10 shares of META for $892")

BANK TRANSACTIONS (credit card charges):
- category="bank_transaction", action="generate"
- description: merchant name and amount (e.g., "COSTCO $27.54")

Email: From: {sender}
Subject: {subject}
Body: {body}

Return ONLY valid JSON. Example:
{"category":"trade_confirmation","action":"read","vendor":"","amount":0,"date":"","card_last4":"0000","description":"Bought 10 shares of META"}

{"category":"bank_transaction","action":"generate","vendor":"COSTCO","amount":27.54,"date":"2026-06-08","card_last4":"1234","description":"COSTCO $27.54"}""",

    "extraction_retry": """Extract transaction details. Return JSON with: vendor, amount, date, card_last4, description.

For stock trades: amount=0, description="Trade summary"
For bank charges: amount=dollar value, description="Store name $amount"

Email: {sender} {subject} {body}

Return: {"vendor": "", "amount": 0.00, "date": "", "card_last4": "0000", "description": ""}"""
}

gmail_dir = Path("/home/john/myrepo/ai_agent/agents/gmail")
machine_id = get_machine_id()
salt = b'ai_agent_permanent_salt_v2'

kdf = PBKDF2HMAC(
    algorithm=hashes.SHA256(),
    length=32,
    salt=salt,
    iterations=100000,
)
key = base64.urlsafe_b64encode(kdf.derive(machine_id.encode()))
cipher = Fernet(key)

encrypted = cipher.encrypt(json.dumps(prompts).encode())
prompt_file = gmail_dir / "prompts.enc"
prompt_file.write_bytes(encrypted)
prompt_file.chmod(0o600)

print("✅ Updated prompts.enc with description field")
print(f"   Classification prompt length: {len(prompts['classification'])}")
