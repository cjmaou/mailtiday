#!/usr/bin/env python3
# ============================================================
# Script: debug_agent_llm.py
# Purpose: Debug what LLM returns inside the agent
# ============================================================

print("\n" + "=" * 60)
with open(__file__) as f:
    print(''.join(f.readlines()[:4]), end='')
print("=" * 60 + "\n")

import sys
sys.path.insert(0, '/home/john/myrepo/ai_agent')

from config.settings import get_settings
from utils.llm_utils import LLMClient
from agents.credit_card_chain import create_credit_card_chain
from agents.structured_bank_cache import get_structured_bank_cache
from agents.secure_bank_loader import get_bank_prompt
import pdfplumber
import json
import re

settings = get_settings()
llm_client = LLMClient(settings)
structured_cache = get_structured_bank_cache()

# Clear cache
structured_cache.clear()

# Extract PDF text
pdf_path = '/home/john/myrepo/ai_agent/input/credit_cards/2026-05-14.pdf'
with pdfplumber.open(pdf_path) as pdf:
    content = ''
    for page in pdf.pages:
        text = page.extract_text()
        if text:
            content += text

# Get prompt directly
prompt_template = get_bank_prompt('extraction')
prompt = prompt_template.format(filename='2026-05-14.pdf', content=content[:8000])

print("Calling LLM with prompt...")
response = llm_client.generate(prompt)

print("\n" + "=" * 60)
print("RAW RESPONSE:")
print("=" * 60)
print(response)
print("=" * 60)

# Test the chain's parsing
chain = create_credit_card_chain(llm_client)
try:
    results = chain.process_pdf(content, '2026-05-14.pdf')
    print(f"\nChain returned {len(results)} transactions")
    for r in results:
        print(f"  {r.merchant}: ${r.amount}")
except Exception as e:
    print(f"\nChain error: {e}")
    import traceback
    traceback.print_exc()
