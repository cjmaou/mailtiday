#!/usr/bin/env python3
# ============================================================
# Script: decrypt_enc_file.py
# Purpose: Decrypt .enc file (requires ENCRYPTION_KEY)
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

# Get the encryption key
settings = get_settings()
key = settings.encryption_key

if not key:
    print("❌ ENCRYPTION_KEY not found in settings")
    sys.exit(1)

cipher = Fernet(key.encode())

# Files to decrypt (add paths as needed)
enc_files = {
    "prompts.enc": "/home/john/myrepo/ai_agent/agents/gmail/prompts.enc",
    "examples.enc": "/home/john/myrepo/ai_agent/agents/gmail/examples.enc",
    "classification_patterns.enc": "/home/john/myrepo/ai_agent/agents/classification_patterns.enc",
    "bank_prompt.enc": "/home/john/myrepo/ai_agent/agents/bank_prompt.enc",
}

for name, path in enc_files.items():
    enc_file = Path(path)
    if not enc_file.exists():
        print(f"⚠️ {name} not found")
        continue
    
    try:
        encrypted = enc_file.read_bytes()
        decrypted = cipher.decrypt(encrypted)
        
        # Try to parse as JSON
        try:
            data = json.loads(decrypted)
            print(f"\n📄 {name} (decrypted JSON):")
            if isinstance(data, dict):
                for k, v in data.items():
                    preview = str(v)[:100] + "..." if len(str(v)) > 100 else str(v)
                    print(f"   {k}: {preview}")
            else:
                print(f"   {data}")
        except json.JSONDecodeError:
            # Not JSON, show as text preview
            preview = decrypted[:200].decode('utf-8', errors='ignore')
            print(f"\n📄 {name} (decrypted text preview):")
            print(f"   {preview}...")
            
    except Exception as e:
        print(f"❌ Failed to decrypt {name}: {e}")

print("\n" + "=" * 60)
