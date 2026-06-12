#!/usr/bin/env python3
# ============================================================
# Script: test_amex_learning.py
# Purpose: Test Amex extraction with self-learning
# ============================================================

# Print script identification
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

# Clear cache to force re-learning
cache_file = Path('/home/john/myrepo/ai_agent/agents/structured_bank_cache.enc')
if cache_file.exists():
    cache_file.unlink()
    print("Cleared structured cache")

# Move PDF back if needed
pdf_file = Path('/home/john/myrepo/ai_agent/input/credit_cards/2026-05-14.pdf')
if not pdf_file.exists():
    processed = Path('/home/john/myrepo/ai_agent/input/credit_cards/processed/2026-05-14.pdf')
    if processed.exists():
        import shutil
        shutil.move(str(processed), str(pdf_file))
        print("Moved PDF back to input")

# Clear CSV
csv_file = Path('/home/john/myrepo/ai_agent/output/credits/credit_details_2026_06.csv')
if csv_file.exists():
    csv_file.unlink()
    print("Cleared CSV")

settings = get_settings()
llm_client = LLMClient(settings)
agent = CreditCardAgent(settings, llm_client)

print("\n" + "=" * 60)
print("PROCESSING AMEX STATEMENT (FIRST RUN - LEARNING)")
print("=" * 60)

result = agent.process_statements()
print(f"\nNew transactions: {result.get('new_transactions', 0)}")
print(f"Failed: {result.get('failed_files')}")

# Check learned patterns
try:
    from agents.structured_bank_cache import get_structured_bank_cache
    cache = get_structured_bank_cache()
    print(f"\nPatterns learned: {len(cache.patterns)}")
    for p in cache.patterns:
        print(f"  - Bank: {p.bank_name}, Confidence: {p.confidence}, Uses: {p.uses}")
except Exception as e:
    print(f"Could not get patterns: {e}")

# Show extracted merchants
print("\n" + "=" * 60)
print("EXTRACTED MERCHANTS")
print("=" * 60)
if csv_file.exists():
    import csv
    with open(csv_file) as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        for row in rows:
            print(f"  {row['merchant']:35} | ${row['amount']}")
else:
    print("No CSV file created")
