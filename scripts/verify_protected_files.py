#!/usr/bin/env python3
# ============================================================
# Script: verify_protected_files.py
# Purpose: Verify all protected .enc files are valid
# ============================================================

import sys
print("\n" + "=" * 60)
with open(__file__) as f:
    print(''.join(f.readlines()[:5]), end='')
print("=" * 60 + "\n")

import sys
sys.path.insert(0, '/home/john/myrepo/ai_agent')

from pathlib import Path
from config.settings import get_settings
from cryptography.fernet import Fernet
import json

settings = get_settings()
key = settings.encryption_key

if not key:
    print("❌ ENCRYPTION_KEY not found in settings")
    sys.exit(1)

cipher = Fernet(key.encode())

# Files to verify
files_to_verify = [
    ("agents/gmail/prompts.enc", "Gmail prompts"),
    ("agents/gmail/examples.enc", "Gmail examples"),
    ("agents/classification_patterns.enc", "Trade patterns"),
    ("agents/bank_prompt.enc", "Bank prompts"),
    ("agents/credit_card_patterns.enc", "Bank patterns"),
    ("agents/structured_patterns.enc", "Structured patterns (may be empty)"),
    ("agents/structured_bank_cache.enc", "Bank structured cache (may be empty)"),
]

print("🔐 VERIFYING PROTECTED FILES\n" + "-" * 40)

all_valid = True
for file_path, description in files_to_verify:
    full_path = Path('/home/john/myrepo/ai_agent') / file_path
    if not full_path.exists():
        print(f"⚠️ {description}: file not found (will be created on first run)")
        continue
    
    try:
        encrypted = full_path.read_bytes()
        decrypted = cipher.decrypt(encrypted)
        data = json.loads(decrypted)
        
        size = full_path.stat().st_size
        print(f"✅ {description}: valid ({size} bytes)")
        
        # Show brief content info
        if isinstance(data, dict):
            keys = list(data.keys())
            print(f"   Keys: {keys}")
        elif isinstance(data, list):
            print(f"   Items: {len(data)}")
            
    except Exception as e:
        print(f"❌ {description}: INVALID - {e}")
        all_valid = False

print("\n" + "-" * 40)
if all_valid:
    print("✅ All protected files are valid and encrypted")
else:
    print("❌ Some protected files are invalid. Run rebuild scripts.")

# Also verify the agent can load them
print("\n📖 TESTING AGENT LOADING...")
try:
    from gmail.secure_loader import get_prompt
    prompt = get_prompt("classification")
    print(f"✅ Gmail prompt loaded: {len(prompt)} chars")
except Exception as e:
    print(f"❌ Failed to load Gmail prompt: {e}")

try:
    from credit_cards.secure_bank_loader import get_bank_prompt
    bank_prompt = get_bank_prompt("extraction")
    print(f"✅ Bank prompt loaded: {len(bank_prompt)} chars")
except Exception as e:
    print(f"❌ Failed to load bank prompt: {e}")

try:
    from credit_cards.bank_pattern_loader import get_bank_pattern_loader
    patterns = get_bank_pattern_loader()
    print(f"✅ Bank patterns loaded: {len(patterns.get_all_patterns())} banks")
except Exception as e:
    print(f"❌ Failed to load bank patterns: {e}")

print("\n" + "=" * 60)
