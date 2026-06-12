#!/usr/bin/env python3
# ============================================================
# Script: debug_llm_response.py
# Purpose: Debug LLM response format
# ============================================================

print("\n" + "=" * 60)
with open(__file__) as f:
    print(''.join(f.readlines()[:4]), end='')
print("=" * 60 + "\n")

import sys
sys.path.insert(0, '/home/john/myrepo/ai_agent')

from config.settings import get_settings
from utils.llm_utils import LLMClient
from agents.secure_bank_loader import get_bank_prompt
import pdfplumber
import json
import re

settings = get_settings()
llm_client = LLMClient(settings)

# Extract PDF text
pdf_path = '/home/john/myrepo/ai_agent/input/credit_cards/2026-05-14.pdf'
with pdfplumber.open(pdf_path) as pdf:
    content = ''
    for page in pdf.pages:
        text = page.extract_text()
        if text:
            content += text

# Get prompt
prompt_template = get_bank_prompt('extraction')
content_preview = content[:5000]
prompt = prompt_template.format(filename='2026-05-14.pdf', content=content_preview)

print("Calling LLM...")
response = llm_client.generate(prompt)

print("\n" + "=" * 60)
print("RAW LLM RESPONSE:")
print("=" * 60)
print(repr(response))
print("=" * 60)

# Try to parse
try:
    # Try direct JSON parse
    data = json.loads(response)
    print("Direct parse succeeded")
except json.JSONDecodeError as e:
    print(f"Direct parse failed: {e}")
    
    # Try to extract JSON
    json_match = re.search(r'\{.*\}', response, re.DOTALL)
    if json_match:
        json_str = json_match.group()
        print(f"\nExtracted JSON: {json_str[:200]}...")
        try:
            data = json.loads(json_str)
            print("Extracted parse succeeded")
        except json.JSONDecodeError as e2:
            print(f"Extracted parse failed: {e2}")
