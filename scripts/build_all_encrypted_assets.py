#!/usr/bin/env python3
"""
Unified script to build ALL encrypted assets:
1. prompts.enc - LLM prompts from classify.py
2. examples.enc - Classification examples from classification_examples.json
3. classification_patterns.enc - Pattern matching rules
"""

import json
import re
import base64
import hashlib
import platform
import uuid
import sys
from pathlib import Path
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

# ============================================================================
# Path Configuration
# ============================================================================

SCRIPT_DIR = Path(__file__).parent
PROJECT_ROOT = SCRIPT_DIR.parent  # /home/john/myrepo/ai_agent
GMAIL_DIR = PROJECT_ROOT / "agents" / "gmail"

print(f"Project root: {PROJECT_ROOT}")
print(f"Gmail directory: {GMAIL_DIR}")
print()

# ============================================================================
# Encryption Helpers
# ============================================================================

def get_machine_id():
    """Get unique machine identifier for encryption binding."""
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


def get_cipher():
    """Get encryption cipher bound to this machine."""
    machine_id = get_machine_id()
    salt = b'ai_agent_permanent_salt_v2'
    
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=100000,
    )
    key = base64.urlsafe_b64encode(kdf.derive(machine_id.encode()))
    return Fernet(key)


def encrypt_and_save(data, filename):
    """Encrypt data and save to file."""
    cipher = get_cipher()
    encrypted = cipher.encrypt(json.dumps(data).encode())
    filepath = GMAIL_DIR / filename
    filepath.write_bytes(encrypted)
    filepath.chmod(0o600)
    print(f"✅ Created {filename} ({len(encrypted)} bytes)")
    return filepath


# ============================================================================
# Asset Builders
# ============================================================================

def build_prompts():
    """Extract prompts from classify.py and encrypt as prompts.enc."""
    print("\n📝 Building prompts.enc...")
    
    classify_path = GMAIL_DIR / "classify.py"
    
    if not classify_path.exists():
        print(f"   ❌ classify.py not found at {classify_path}")
        return False
    
    content = classify_path.read_text()
    
    # Extract prompts
    classification_match = re.search(r'CLASSIFICATION_PROMPT_TEMPLATE\s*=\s*\"\"\"(.*?)\"\"\"', content, re.DOTALL)
    extraction_match = re.search(r'EXTRACTION_RETRY_PROMPT\s*=\s*\"\"\"(.*?)\"\"\"', content, re.DOTALL)
    
    if not classification_match:
        print("   ⚠️ CLASSIFICATION_PROMPT_TEMPLATE not found")
        return False
    
    prompts = {
        'classification': classification_match.group(1) if classification_match else "",
        'extraction_retry': extraction_match.group(1) if extraction_match else ""
    }
    
    encrypt_and_save(prompts, "prompts.enc")
    print(f"   📊 Classification prompt: {len(prompts['classification'])} chars")
    print(f"   📊 Extraction prompt: {len(prompts['extraction_retry'])} chars")
    return True


def build_examples():
    """Migrate classification_examples.json to encrypted examples.enc."""
    print("\n📚 Building examples.enc...")
    
    old_file = GMAIL_DIR / "classification_examples.json"
    
    if old_file.exists():
        with open(old_file, 'r') as f:
            examples = json.load(f)
        print(f"   📊 Loaded {len(examples)} examples from classification_examples.json")
        
        encrypt_and_save(examples, "examples.enc")
        print("   ✅ Created examples.enc")
    else:
        # Create empty examples file
        print("   ⚠️ No classification_examples.json found, creating empty examples.enc")
        encrypt_and_save([], "examples.enc")
    
    return True


def build_patterns():
    """Build classification patterns as classification_patterns.enc."""
    print("\n🔐 Building classification_patterns.enc...")
    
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
    
    encrypt_and_save(patterns, "classification_patterns.enc")
    print(f"   📊 Built {len(patterns)} pattern categories")
    return True


# ============================================================================
# Main
# ============================================================================

def main():
    print("=" * 60)
    print("🔐 Building All Encrypted Assets")
    print("=" * 60)
    
    # Ensure gmail directory exists
    GMAIL_DIR.mkdir(parents=True, exist_ok=True)
    
    # Build all assets
    success = True
    success = build_prompts() and success
    success = build_examples() and success
    success = build_patterns() and success
    
    print("\n" + "=" * 60)
    if success:
        print("✅ All encrypted assets built successfully!")
        print("\nFiles created:")
        for f in ["prompts.enc", "examples.enc", "classification_patterns.enc"]:
            filepath = GMAIL_DIR / f
            if filepath.exists():
                size = filepath.stat().st_size
                print(f"   📁 {f} ({size} bytes)")
    else:
        print("❌ Some assets failed to build")
    print("=" * 60)


if __name__ == "__main__":
    main()
