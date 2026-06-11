#!/usr/bin/env python3
"""Create empty examples.enc file."""

import json
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from config.settings import get_settings
from cryptography.fernet import Fernet

def main():
    try:
        settings = get_settings()
        key = settings.encryption_key
        
        if not key:
            print("❌ ENCRYPTION_KEY not found in settings")
            print("   Add to .env: ENCRYPTION_KEY=your-key-here")
            sys.exit(1)
        
        print(f"✅ Found encryption key")
        
        cipher = Fernet(key.encode())
        
        # Empty examples list
        examples = []
        
        encrypted = cipher.encrypt(json.dumps(examples).encode())
        
        gmail_dir = project_root / "agents" / "gmail"
        examples_file = gmail_dir / "examples.enc"
        examples_file.write_bytes(encrypted)
        
        print(f"✅ Created {examples_file} ({len(encrypted)} bytes)")
        
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

if __name__ == "__main__":
    main()
