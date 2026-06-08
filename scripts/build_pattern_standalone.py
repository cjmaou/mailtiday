# scripts/build_patterns_standalone.py (corrected)

#!/usr/bin/env python3
"""
Standalone script to create encrypted classification patterns.
"""

import json
import base64
import hashlib
import platform
import uuid
from pathlib import Path
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC


def get_machine_id():
    """Get unique machine identifier."""
    identifiers = [
        platform.node(),
        str(uuid.getnode()),
        platform.machine(),
    ]
    try:
        with open('/etc/machine-id', 'r') as f:
            identifiers.append(f.read().strip())
    except:
        pass
    combined = "|".join(identifiers)
    return hashlib.sha256(combined.encode()).hexdigest()[:32]


def create_encrypted_patterns():
    """Create encrypted classification patterns file."""
    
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
                r'msft',
                r'microsoft.*share',
                r'stock.*confirm',
            ],
            "phrases": [
                "trade confirmation(s) are now available",
                "documents section of our secure online platform",
            ],
            "action": "read",
            "category": "marketing"
        },
        "order_confirmation": {
            "patterns": [
                r'order\s*[#:]\s*\d+',
                r'confirmation\s*[#:]\s*\d+',
                r'thank you for your order',
            ],
            "action_no_attachment": "read",
            "action_with_attachment": "download",
            "category_no_attachment": "marketing",
            "category_with_attachment": "vendor_receipt"
        },
        "marketing": {
            "patterns": [
                r'unsubscribe',
                r'newsletter',
                r'limited time',
                r'last chance',
                r'enrollment closes',
                r'click here to join',
                r'promo code',
                r'% off',
            ],
            "action": "read",
            "category": "marketing"
        },
        "bank_transaction": {
            "patterns": [
                r'charged.*\$\d+\.\d{2}',
                r'purchase of.*\$\d+\.\d{2}',
                r'your card was charged',
            ],
            "action": "generate",
            "category": "bank_transaction"
        }
    }
    
    # Get machine ID and create cipher
    machine_id = get_machine_id()
    salt = b'classification_patterns_salt_v1'
    
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=200000,
    )
    key = base64.urlsafe_b64encode(kdf.derive(machine_id.encode()))
    cipher = Fernet(key)
    
    # Encrypt
    encrypted = cipher.encrypt(json.dumps(patterns).encode())
    
    # Save to the correct gmail directory
    # The script is in scripts/, so parent is project root
    script_dir = Path(__file__).parent
    project_root = script_dir.parent
    gmail_dir = project_root  / "agents" / "gmail"
    gmail_dir.mkdir(parents=True, exist_ok=True)
    pattern_file = gmail_dir / "classification_patterns.enc"
    pattern_file.write_bytes(encrypted)
    pattern_file.chmod(0o600)
    
    print(f"✅ Created encrypted patterns file: {pattern_file}")
    print(f"   Size: {len(encrypted)} bytes")
    return True


if __name__ == "__main__":
    create_encrypted_patterns()