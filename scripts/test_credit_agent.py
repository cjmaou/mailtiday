#!/usr/bin/env python3
import sys
sys.path.insert(0, '/home/john/myrepo/ai_agent')

from config.settings import get_settings
from utils.llm_utils import LLMClient
from agents.credit_card_agent import CreditCardAgent
import csv
from pathlib import Path

settings = get_settings()
llm_client = LLMClient(settings)
agent = CreditCardAgent(settings, llm_client)

result = agent.process_statements()
print(f'New transactions: {result.get("new_transactions", 0)}')
print(f'Failed files: {result.get("failed_files")}')

csv_path = Path('output/credits/credit_details_2026_06.csv')
if csv_path.exists():
    print('\nExtracted merchants:')
    with open(csv_path) as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        for row in rows[-6:]:
            print(f'  {row["merchant"]:35} | ${row["amount"]}')
