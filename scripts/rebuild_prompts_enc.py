#!/usr/bin/env python3
"""Rebuild prompts.enc from prompts-license.env."""

import json
import sys
import re
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from config.settings import get_settings
from cryptography.fernet import Fernet

def main():
    gmail_dir = project_root / "agents" / "gmail"
    env_path = gmail_dir / "prompts-license.env"
    
    if not env_path.exists():
        print(f"❌ prompts-license.env not found at {env_path}")
        sys.exit(1)
    
    # Read the entire file
    content = env_path.read_text()
    
    # Extract CLASSIFICATION_PROMPT between the markers
    classification_match = re.search(
        r'CLASSIFICATION_PROMPT\s*=\s*"""(.*?)"""',
        content,
        re.DOTALL
    )
    
    # Extract EXTRACTION_RETRY_PROMPT
    extraction_match = re.search(
        r'EXTRACTION_RETRY_PROMPT\s*=\s*"""(.*?)"""',
        content,
        re.DOTALL
    )
    
    if not classification_match:
        print("❌ CLASSIFICATION_PROMPT not found")
        sys.exit(1)
    
    classification_prompt = classification_match.group(1).strip()
    extraction_prompt = extraction_match.group(1).strip() if extraction_match else ""
    
    print(f"CLASSIFICATION_PROMPT length: {len(classification_prompt)}")
    print(f"EXTRACTION_RETRY_PROMPT length: {len(extraction_prompt)}")
    
    # Get encryption key
    settings = get_settings()
    key = settings.encryption_key
    
    if not key:
        print("❌ ENCRYPTION_KEY not found in settings")
        sys.exit(1)
    
    cipher = Fernet(key.encode())
    
    prompts_data = {
        'classification': classification_prompt,
        'extraction_retry': extraction_prompt
    }
    
    encrypted = cipher.encrypt(json.dumps(prompts_data).encode())
    prompts_enc = gmail_dir / "prompts.enc"
    prompts_enc.write_bytes(encrypted)
    
    print(f"✅ Updated {prompts_enc} ({len(encrypted)} bytes)")

if __name__ == "__main__":
    main()
