#!/usr/bin/env python3
# ============================================================
# Script: debug_llm_direct.py
# Purpose: Debug LLM response without using bank_prompt.enc
# ============================================================

print("\n" + "=" * 60)
with open(__file__) as f:
    print(''.join(f.readlines()[:4]), end='')
print("=" * 60 + "\n")

import sys
sys.path.insert(0, '/home/john/myrepo/ai_agent')

from config.settings import get_settings
from utils.llm_utils import LLMClient
import pdfplumber
import json
import re

settings = get_settings()
llm_client = LLMClient(settings)

# Extract PDF text - preserve merchant names
pdf_path = '/home/john/myrepo/ai_agent/input/credit_cards/2026-05-14.pdf'
print(f"Reading PDF: {pdf_path}")
with pdfplumber.open(pdf_path) as pdf:
    content = ''
    for page in pdf.pages:
        text = page.extract_text()
        if text:
            # Only remove account numbers and card numbers, keep merchant names
            # Remove card numbers (16 digits or 4 groups)
            text = re.sub(r'\b\d{4}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}\b', '[CARD]', text)
            # Remove account numbers
            text = re.sub(r'\b\d{10,}\b', '[ACCT]', text)
            # Keep merchant names (they are usually uppercase words)
            content += text

print(f"PDF content length: {len(content)} chars")

# Show sample lines with dollar amounts to verify merchants are visible
print("\nSample lines with dollar amounts:")
lines = content.split('\n')
for line in lines:
    if '$' in line:
        print(f"  {line[:100]}")
        if len([l for l in lines if '$' in l]) > 10:
            break

prompt = f"""
Extract credit card transactions from this PDF. Look for lines with dates and dollar amounts.

Look for patterns like: 04/20/26 STORE NAME $8.46

Return ONLY a JSON object with a key 'transactions' containing an array.

Each transaction object must have: date, merchant, amount.

Example: {{"transactions": [{{"date": "2026-04-20", "merchant": "COSTCO", "amount": 8.46}}]}}

If no transactions found, return {{"transactions": []}}

PDF content:
{content[:8000]}
"""

print("\nCalling LLM...")
response = llm_client.generate(prompt)

print("\n" + "=" * 60)
print("RAW LLM RESPONSE:")
print("=" * 60)
print(response)
print("=" * 60)

# Try to parse
try:
    clean = re.sub(r'```json|```', '', response).strip()
    data = json.loads(clean)
    print(f"\n✅ Successfully parsed!")
    print(f"Found {len(data.get('transactions', []))} transactions")
    for tx in data.get('transactions', [])[:10]:
        merchant = tx.get('merchant', 'Unknown')
        # Skip if merchant is placeholder
        if merchant not in ['[NAME]', '[CARD]', '[ACCT]', '']:
            print(f"  {merchant}: ${tx.get('amount')}")
except json.JSONDecodeError as e:
    print(f"\n❌ Parse error: {e}")
    print(f"Response was: {response[:500]}")
