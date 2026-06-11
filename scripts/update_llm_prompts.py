#!/usr/bin/env python3
"""Update LLM prompts to explicitly exclude stock trades."""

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

# EXTREMELY explicit prompt with clear examples
prompts = {
    "classification": """You are a classifier for financial emails. Return ONLY valid JSON.

STOCK TRADES ARE NOT BANK TRANSACTIONS. STOCK TRADES SHOULD NOT GENERATE RECEIPTS.

CLASSIFICATION RULES (in order of priority):

1. STOCK/INVESTMENT TRADE CONFIRMATION → category="trade_confirmation", action="read", amount=0
   Keywords: "bought", "sold", "share", "stock", "trade confirmation", "executed", "order filled", "quantity", "position", "brokerage"
   Examples:
   - "You bought 10 shares of META for $892" → trade_confirmation
   - "Your order to sell 5 shares of AAPL was executed" → trade_confirmation
   - "Trade confirmation - MSFT" → trade_confirmation
   - "You sold 100 shares at $50.00 each" → trade_confirmation

2. BANK/CREDIT CARD TRANSACTION → category="bank_transaction", action="generate"
   Keywords: "charged", "your card was charged", "purchase of $", "payment of $", "transaction amount"
   These are for ACTUAL PRODUCTS/SERVICES you bought at a store.
   Examples:
   - "Your card was charged $27.54 at COSTCO" → bank_transaction
   - "Purchase of $15.67 at Starbucks" → bank_transaction
   - "Amazon charged $49.99 for your order" → bank_transaction

3. NEWSLETTER/MARKETING → category="marketing", action="read"
4. VENDOR RECEIPT (has attachment) → category="vendor_receipt", action="download"
5. PERSONAL EMAIL → category="personal", action="keep"

CRITICAL: If you see "bought", "sold", "shares", "stock", "trade" - it is NOT a bank transaction.
Set category="trade_confirmation", action="read", amount=0.

Return ONLY valid JSON. No explanations.

Email to classify:
From: {sender}
Subject: {subject}
Body: {body}

Return JSON with these exact keys: category, action, vendor, amount, date, card_last4""",

    "extraction_retry": """Extract transaction details. Return ONLY JSON.

For STOCK TRADES: amount=0, vendor=""
For BANK CHARGES: extract actual dollar amount

Email: {sender} {subject} {body}

Return: {"vendor": "", "amount": 0.00, "date": "", "card_last4": "0000"}"""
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

print("✅ Updated prompts.enc")
print("   Now explicitly tells LLM: stock trades = trade_confirmation (not bank_transaction)")
print(f"   Classification prompt length: {len(prompts['classification'])}")
