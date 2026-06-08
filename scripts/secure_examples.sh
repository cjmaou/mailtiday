#!/bin/bash
# scripts/secure_examples.sh

# Convert existing classification_examples.json to encrypted format

cd /home/john/myrepo/ai_agent/agents/gmail

python -c "
import json
import base64
from pathlib import Path
from cryptography.fernet import Fernet

# Load existing examples
examples_file = Path('classification_examples.json')
if examples_file.exists():
    examples = json.loads(examples_file.read_text())
    print(f'Loaded {len(examples)} existing examples')
    
    # Generate key (in production, use license key)
    key = Fernet.generate_key()
    cipher = Fernet(key)
    
    # Encrypt
    encrypted = cipher.encrypt(json.dumps(examples).encode())
    
    # Save encrypted
    Path('examples.enc').write_bytes(encrypted)
    print('✅ Created examples.enc')
    
    # Create obfuscated version for community tier
    obfuscated = base64.b64encode(json.dumps(examples).encode()).decode()
    Path('examples.obf').write_text(obfuscated)
    print('✅ Created examples.obf')
    
    # Remove original (optional - keep for development)
    # examples_file.unlink()
    # print('Removed original classification_examples.json')
else:
    print('No existing examples file found')
"