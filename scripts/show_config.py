#!/usr/bin/env python3
# ============================================================
# Script: show_config.py
# Purpose: Show _load_account_configs method
# ============================================================

import sys
print("\n" + "=" * 60)
with open(__file__) as f:
    print(''.join(f.readlines()[:5]), end='')
print("=" * 60 + "\n")

import os
from pathlib import Path

os.chdir('/home/john/myrepo/ai_agent/agents')

# Show the _load_account_configs method
print("=== _load_account_configs method ===")
import subprocess
result = subprocess.run(
    ['sed', '-n', '/def _load_account_configs/,/^    def /p', 'gmail_account_manager.py'],
    capture_output=True, text=True
)
print(result.stdout[:2000] if result.stdout else "Method not found")

print("\n=== GMAIL_ACCOUNTS from .env ===")
env_file = Path('/home/john/myrepo/ai_agent/.env')
for line in env_file.read_text().split('\n'):
    if 'GMAIL_ACCOUNTS' in line:
        print(line[:500])
