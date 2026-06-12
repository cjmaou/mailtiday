#!/usr/bin/env python3
# ============================================================
# Script: debug_agent_raw.py
# Purpose: Debug with RAW PDF content (no cleaning)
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

# Extract RAW PDF text - NO CLEANING
pdf_path = '/home/john/myrepo/ai_agent/input/credit_cards/2026-05-14.pdf'
print(f"Reading PDF: {pdf_path}")
with pdfplumber.open(pdf_path) as pdf:
    content = ''
    for page in pdf.pages:
        text = page.extract_text()
        if text:
            content += text

print(f"PDF content length: {len(content)} chars")

# Show sample of transaction lines (page 5)
print("\nSample of page 5 (transaction section):")
lines = content.split('\n')
in_transactions = False
for i, line in enumerate(lines):
    if 'FREEDOM MOBILE' in line or 'SOBEYS' in line or 'WILDFLOWER' in line:
        print(f"  {i}: {line[:100]}")
        if len([l for l in lines if 'FREEDOM MOBILE' in l]) > 10:
            break

# Direct prompt with raw content
direct_prompt = """
Extract credit card transactions from this PDF. Look for lines with dates and merchant names in UPPERCASE.

The transaction lines look like this:
"04/20/26 [NAME] CALGARY $8.46"
"04/29/26 FREEDOM MOBILE 877-946-XXXX $20.95"

Return ONLY a JSON object with key 'transactions'. Each transaction must have: date, merchant, amount.

Example: {"transactions": [{"date": "2026-04-20", "merchant": "FREEDOM MOBILE", "amount": 20.95}]}

PDF content:
""" + content[:10000]

print("\nCalling LLM...")
response = llm_client.generate(direct_prompt)

print("\n" + "=" * 60)
print("LLM RESPONSE:")
print("=" * 60)
print(response)
print("=" * 60)

try:
    clean = re.sub(r'```json|```', '', response).strip()
    data = json.loads(clean)
    print(f"\n✅ Found {len(data.get('transactions', []))} transactions")
    for tx in data.get('transactions', [])[:10]:
        print(f"  {tx.get('merchant')}: ${tx.get('amount')}")
except Exception as e:
    print(f"Error: {e}")
