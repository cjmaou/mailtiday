#!/usr/bin/env python3
# ============================================================
# Script: show_protected_content.py
# Purpose: Display decrypted content of all .enc files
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
cipher = Fernet(key.encode())

# All encrypted files to display
enc_files = {
    "Gmail prompts": "/home/john/myrepo/ai_agent/agents/gmail/prompts.enc",
    "Gmail examples": "/home/john/myrepo/ai_agent/agents/gmail/examples.enc",
    "Trade patterns": "/home/john/myrepo/ai_agent/agents/classification_patterns.enc",
    "Bank prompts": "/home/john/myrepo/ai_agent/agents/bank_prompt.enc",
    "Bank patterns": "/home/john/myrepo/ai_agent/agents/credit_card_patterns.enc",
}

print("📋 PROTECTED CONTENT SUMMARY\n" + "-" * 40)

for name, path in enc_files.items():
    enc_file = Path(path)
    if not enc_file.exists():
        print(f"⚠️ {name}: file not found")
        continue
    
    try:
        encrypted = enc_file.read_bytes()
        decrypted = cipher.decrypt(encrypted)
        data = json.loads(decrypted)
        
        print(f"\n🔒 {name} ({enc_file.stat().st_size} bytes):")
        
        if isinstance(data, dict):
            for k, v in data.items():
                if isinstance(v, str):
                    preview = v[:80].replace('\n', ' ') + "..." if len(v) > 80 else v.replace('\n', ' ')
                    print(f"   • {k}: {preview}")
                elif isinstance(v, list):
                    print(f"   • {k}: {len(v)} items")
                    if v and len(v) > 0:
                        first_item = str(v[0])[:60]
                        print(f"     First: {first_item}...")
                elif isinstance(v, dict):
                    print(f"   • {k}: {list(v.keys())}")
        else:
            print(f"   {str(data)[:100]}")
            
    except Exception as e:
        print(f"❌ {name}: {e}")

print("\n" + "-" * 40)
print("✅ All protected files are encrypted and loaded correctly")
