#!/usr/bin/env python3
# ============================================================
# Script: fix_classification_patterns.py
# Purpose: Recreate classification_patterns.enc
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

# Classification patterns (for trade confirmation detection)
patterns = {
    "trade_confirmation": {
        "patterns": [
            r'trade confirmation',
            r'national bank direct brokerage',
            r'share[s]?\s+\d+',
            r'quantity:\s*\d+',
            r'executed.*share',
            r'your .* order was executed',
            r'purchase of \d+ share',
        ],
        "phrases": [
            "trade confirmation(s) are now available",
            "documents section of our secure online platform",
        ],
        "action": "read",
        "category": "marketing"
    }
}

# Save to agents directory
agents_dir = Path('/home/john/myrepo/ai_agent/agents')
encrypted = cipher.encrypt(json.dumps(patterns).encode())
pattern_file = agents_dir / "classification_patterns.enc"
pattern_file.write_bytes(encrypted)

print(f"✅ Recreated classification_patterns.enc ({len(encrypted)} bytes)")

# Verify
decrypted = cipher.decrypt(encrypted)
verified = json.loads(decrypted)
print(f"✅ Verified: {list(verified.keys())}")
