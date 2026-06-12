#!/usr/bin/env python3
# ============================================================
# Script: debug_agent_direct.py
# Purpose: Debug with direct prompt (bypass bank_prompt.enc)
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

# Extract PDF text
pdf_path = '/home/john/myrepo/ai_agent/input/credit_cards/2026-05-14.pdf'
print(f"Reading PDF: {pdf_path}")
with pdfplumber.open(pdf_path) as pdf:
    content = ''
    for page in pdf.pages:
        text = page.extract_text()
        if text:
            content += text

print(f"PDF content length: {len(content)} chars")

# Direct prompt - no formatting issues
direct_prompt = """
Extract credit card transactions from this PDF. Look for lines with dates and dollar amounts.

Look for patterns like: 04/20/26 STORE NAME $8.46

Return ONLY a JSON object. The JSON must have a key called 'transactions' with an array of transaction objects.

Each transaction object must have these fields: date, merchant, amount.

Example output: {"transactions": [{"date": "2026-04-20", "merchant": "COSTCO", "amount": 8.46}]}

If no transactions found, return {"transactions": []}

Here is the PDF content:
""" + content[:8000]

print("\nCalling LLM...")
response = llm_client.generate(direct_prompt)

print("\n" + "=" * 60)
print("RAW LLM RESPONSE:")
print("=" * 60)
print(response)
print("=" * 60)

# Parse the response
try:
    clean = re.sub(r'```json|```', '', response).strip()
    data = json.loads(clean)
    print(f"\n✅ Found {len(data.get('transactions', []))} transactions")
    for tx in data.get('transactions', [])[:10]:
        print(f"  {tx.get('merchant')}: ${tx.get('amount')}")
except json.JSONDecodeError as e:
    print(f"\n❌ Parse error: {e}")
    # Try to fix common issues
    fixed = re.sub(r'"transactions":\s*"({.*})"', r'"transactions": \1', response)
    try:
        data = json.loads(fixed)
        print(f"Fixed! Found {len(data.get('transactions', []))} transactions")
    except:
        print("Could not fix")
