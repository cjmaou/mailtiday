#!/usr/bin/env python3
# ============================================================
# Script: test_final.py
# Purpose: Test full credit card agent with raw PDF content
# ============================================================

print("\n" + "=" * 60)
with open(__file__) as f:
    print(''.join(f.readlines()[:4]), end='')
print("=" * 60 + "\n")

import sys
sys.path.insert(0, '/home/john/myrepo/ai_agent')

from config.settings import get_settings
from utils.llm_utils import LLMClient
from agents.credit_card_agent import CreditCardAgent
from pathlib import Path
import shutil

# Clear cache
cache_file = Path('/home/john/myrepo/ai_agent/agents/structured_bank_cache.enc')
if cache_file.exists():
    cache_file.unlink()
    print("Cleared structured cache")

# Ensure PDF is in input folder
pdf_file = Path('/home/john/myrepo/ai_agent/input/credit_cards/2026-05-14.pdf')
if not pdf_file.exists():
    for folder in ['processed', 'failed']:
        src = Path(f'/home/john/myrepo/ai_agent/input/credit_cards/{folder}/2026-05-14.pdf')
        if src.exists():
            shutil.move(str(src), str(pdf_file))
            print(f"Moved PDF from {folder}")
            break

# Clear CSV
csv_file = Path('/home/john/myrepo/ai_agent/output/credits/credit_details_2026_06.csv')
if csv_file.exists():
    csv_file.unlink()
    print("Cleared CSV")

settings = get_settings()
llm_client = LLMClient(settings)
agent = CreditCardAgent(settings, llm_client)

print("\n" + "=" * 60)
print("PROCESSING AMEX STATEMENT")
print("=" * 60)

result = agent.process_statements()
print(f"\nNew transactions: {result.get('new_transactions', 0)}")
print(f"Failed: {result.get('failed_files')}")

# Show extracted merchants
print("\n" + "=" * 60)
print("EXTRACTED TRANSACTIONS")
print("=" * 60)
if csv_file.exists():
    import csv
    with open(csv_file) as f:
        reader = csv.DictReader(f)
        for row in reader:
            print(f"  {row['merchant']:45} | ${row['amount']}")
else:
    print("No CSV file created")

# Show learned patterns
try:
    from agents.structured_bank_cache import get_structured_bank_cache
    cache = get_structured_bank_cache()
    print(f"\nPatterns learned: {len(cache.patterns)}")
except:
    pass
