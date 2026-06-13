#!/usr/bin/env python3
# ============================================================
# Script: show_enc_content.py
# Purpose: Display encrypted .enc file content (hex dump)
# ============================================================

import sys
print("\n" + "=" * 60)
with open(__file__) as f:
    print(''.join(f.readlines()[:5]), end='')
print("=" * 60 + "\n")

import sys
sys.path.insert(0, '/home/john/myrepo/ai_agent')

from pathlib import Path
import binascii

# Find all .enc files
enc_files = list(Path('/home/john/myrepo/ai_agent/agents').glob('*.enc'))
enc_files += list(Path('/home/john/.ai_agent/tokens').glob('*.enc'))
enc_files += list(Path('/home/john/.ai_agent').glob('*.enc'))

print(f"Found {len(enc_files)} .enc files\n")

for enc_file in enc_files:
    size = enc_file.stat().st_size
    print(f"📁 {enc_file}")
    print(f"   Size: {size} bytes")
    
    # Show first 32 bytes as hex
    with open(enc_file, 'rb') as f:
        data = f.read(32)
        hex_str = binascii.hexlify(data).decode()
        print(f"   Hex (first 32 bytes): {hex_str[:64]}...")
    
    # Try to decrypt (will fail without key)
    print(f"   Encrypted: YES (cannot read directly)")
    print()
