#!/usr/bin/env python3
# scripts/init_config.py
"""Initialize encrypted configuration files using ENCRYPTION_KEY from .env."""

import os
import sys
import re
import json
import yaml
from pathlib import Path

# Get the project root
project_root = Path(__file__).resolve().parent.parent

# Add project root to Python path
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

# Change to project root
os.chdir(project_root)

print(f"📁 Project root: {project_root}")
print(f"📂 Working directory: {os.getcwd()}")

# Import required modules
try:
    from cryptography.fernet import Fernet
    print("✅ cryptography imported")
except ImportError as e:
    print(f"❌ cryptography not installed: {e}")
    print("   Run: pip install cryptography")
    sys.exit(1)

# ✅ Import from gmail/ (not config/ or src/)
try:
    from gmail.prompt_manager import init_prompt_manager, get_prompt_manager
    print("✅ gmail.prompt_manager imported")
except ImportError as e:
    print(f"❌ Failed to import gmail.prompt_manager: {e}")
    print(f"   Looking for: {project_root / 'gmail' / 'prompt_manager.py'}")
    print(f"   File exists: {(project_root / 'gmail' / 'prompt_manager.py').exists()}")
    print(f"   __init__.py exists: {(project_root / 'gmail' / '__init__.py').exists()}")
    sys.exit(1)

from dotenv import load_dotenv

# Load .env from project root
env_path = project_root / ".env"
if env_path.exists():
    load_dotenv(env_path)
    print(f"✅ Loaded .env from {env_path}")
else:
    print(f"⚠️  .env not found at {env_path}")

# ─── VALIDATION FUNCTIONS ──────────────────────────────────────────────

def validate_encryption_key(key: bytes) -> bool:
    """Validate that the encryption key is properly formatted."""
    try:
        cipher = Fernet(key)
        test_data = b"test"
        encrypted = cipher.encrypt(test_data)
        decrypted = cipher.decrypt(encrypted)
        return decrypted == test_data
    except Exception as e:
        print(f"   ❌ Invalid encryption key: {e}")
        return False


def count_placeholders(text: str) -> dict:
    """Count placeholders in the prompt text."""
    placeholders = ["{sender}", "{subject}", "{body}"]
    counts = {}
    for p in placeholders:
        counts[p] = text.count(p)
    return counts


def count_rules(text: str) -> dict:
    """Count various rules and sections in the prompt."""
    rules = {
        "lines": len(text.splitlines()),
        "characters": len(text),
        "words": len(text.split()),
        "sections": len(re.findall(r'^[A-Z][A-Z\s]+:', text, re.MULTILINE)),
        "bullet_points": len(re.findall(r'^[-*]\s+', text, re.MULTILINE)),
        "json_fields": len(re.findall(r'"\w+":', text)),
        "category_mentions": len(re.findall(r'[A-Z_]+:', text)),
    }
    
    category_pattern = r'-\s*([A-Z_]+):'
    categories = re.findall(category_pattern, text)
    rules["categories"] = len(categories)
    
    rule_pattern = r'\d+\.\s+[A-Z_]+:'
    rules["numbered_rules"] = len(re.findall(rule_pattern, text))
    
    return rules


def validate_file_exists(file_path: Path, description: str) -> bool:
    """Validate that a file exists."""
    if not file_path.exists():
        print(f"   ❌ {description} not found: {file_path}")
        return False
    print(f"   ✅ {description} found: {file_path.name} ({file_path.stat().st_size} bytes)")
    return True


def encrypt_categories_yaml(cipher, config_dir: Path) -> bool:
    """Encrypt categories.yaml to categories.enc."""
    categories_yaml_path = config_dir / "categories.yaml"
    categories_enc_path = config_dir / "categories.enc"
    
    if not categories_yaml_path.exists():
        print(f"\n   ❌ ERROR: categories.yaml not found at: {categories_yaml_path}")
        print(f"   This file is REQUIRED to generate categories.enc.")
        return False
    
    try:
        with open(categories_yaml_path, 'r') as f:
            yaml_content = f.read()
        
        print(f"\n   📝 Found categories.yaml: {len(yaml_content)} chars")
        
        # Validate YAML
        try:
            data = yaml.safe_load(yaml_content)
            num_categories = len(data.get('categories', {}))
            print(f"   ✅ Valid YAML with {num_categories} categories")
        except yaml.YAMLError as e:
            print(f"   ❌ Invalid YAML: {e}")
            return False
        
        # Encrypt and save
        encrypted = cipher.encrypt(yaml_content.encode('utf-8'))
        with open(categories_enc_path, 'wb') as f:
            f.write(encrypted)
        
        print(f"   ✅ Created categories.enc ({len(encrypted)} bytes)")
        return True
    except Exception as e:
        print(f"\n   ❌ Failed to encrypt categories.yaml: {e}")
        return False


def encrypt_fallback_prompt(cipher, config_dir: Path) -> bool:
    """Encrypt prompt_new.txt to fallback.enc if it exists."""
    prompt_new_path = config_dir / "prompt_new.txt"
    fallback_path = config_dir / "fallback.enc"
    
    if not prompt_new_path.exists():
        print(f"\n   ❌ ERROR: prompt_new.txt not found at: {prompt_new_path}")
        print(f"   Please create config/prompt_new.txt with your prompt content.")
        return False
    
    try:
        with open(prompt_new_path, 'r') as f:
            prompt_text = f.read()
        
        print(f"\n   📝 Found prompt_new.txt: {len(prompt_text)} chars, {len(prompt_text.splitlines())} lines")
        
        # Show preview
        lines = prompt_text.splitlines()
        print(f"   📝 First 5 lines:")
        for i, line in enumerate(lines[:5], 1):
            preview = line[:80] + "..." if len(line) > 80 else line
            print(f"      {i}: {preview}")
        
        # Validate placeholders
        placeholders = ["{sender}", "{subject}", "{body}"]
        missing = [p for p in placeholders if p not in prompt_text]
        if missing:
            print(f"\n   ⚠️  Missing placeholders: {', '.join(missing)}")
            print(f"   Add these to your prompt: From: {{sender}}, Subject: {{subject}}, Body: {{body}}")
        
        # Count rules
        rule_stats = count_rules(prompt_text)
        print(f"\n   📊 Content stats:")
        print(f"      Categories: {rule_stats['categories']}")
        print(f"      Numbered rules: {rule_stats['numbered_rules']}")
        print(f"      Lines: {rule_stats['lines']}")
        
        # Encrypt and save
        encrypted = cipher.encrypt(prompt_text.encode('utf-8'))
        with open(fallback_path, 'wb') as f:
            f.write(encrypted)
        
        print(f"\n   ✅ Created fallback.enc ({len(encrypted)} bytes)")
        print(f"      Compression: {len(encrypted)/len(prompt_text):.2f}x")
        
        return True
    except Exception as e:
        print(f"\n   ❌ Failed to encrypt prompt_new.txt: {e}")
        return False


def create_default_templates(cipher, config_dir: Path) -> bool:
    """Create default bank templates directly in config/."""
    print(f"\n   Creating default templates...")
    
    templates = {
        "100": {
            "name": "TD Bank",
            "targets": ["amount", "vendor", "date", "card_last4"],
            "guardrail": "Verify amount is positive"
        },
        "200": {
            "name": "Chase Bank",
            "targets": ["amount", "vendor", "date", "card_last4"],
            "guardrail": "Validate transaction date"
        },
        "300": {
            "name": "American Express",
            "targets": ["amount", "vendor", "date", "card_last4"],
            "guardrail": "Check for fraud indicators"
        },
        "400": {
            "name": "Wells Fargo",
            "targets": ["amount", "vendor", "date", "card_last4"],
            "guardrail": "Verify transaction amount"
        },
        "500": {
            "name": "Citi Bank",
            "targets": ["amount", "vendor", "date", "card_last4"],
            "guardrail": "Check for unusual patterns"
        },
        "600": {
            "name": "Bank of America",
            "targets": ["amount", "vendor", "date", "card_last4"],
            "guardrail": "Validate merchant"
        },
        "700": {
            "name": "Capital One",
            "targets": ["amount", "vendor", "date", "card_last4"],
            "guardrail": "Check for duplicate charges"
        }
    }
    
    all_success = True
    for template_id, template_data in templates.items():
        try:
            template_path = config_dir / f"{template_id}.enc"
            json_data = json.dumps(template_data, indent=2)
            encrypted = cipher.encrypt(json_data.encode('utf-8'))
            with open(template_path, 'wb') as f:
                f.write(encrypted)
            print(f"   ✅ Created {template_id}.enc ({template_data['name']}) - {len(encrypted)} bytes")
        except Exception as e:
            print(f"   ❌ Failed to create {template_id}.enc: {e}")
            all_success = False
    
    return all_success


def validate_all_encrypted_files(config_dir: Path, cipher: Fernet) -> bool:
    """Validate all encrypted files exist and are valid."""
    print("\n🔍 Validating all encrypted files...")
    all_valid = True
    
    # Required files
    required_files = [
        ("categories.enc", "categories config"),
        ("lookup.enc", "domain lookup"),
        ("fallback.enc", "fallback prompt"),
    ]
    
    for filename, description in required_files:
        file_path = config_dir / filename
        if not file_path.exists():
            print(f"   ❌ {filename} not found! Required for operation.")
            all_valid = False
        else:
            size = file_path.stat().st_size
            print(f"   ✅ {filename} exists ({size} bytes)")
            
            # Try to decrypt
            try:
                with open(file_path, 'rb') as f:
                    encrypted_data = f.read()
                cipher.decrypt(encrypted_data)
                print(f"      ✅ {filename} can be decrypted")
            except Exception as e:
                print(f"      ❌ {filename} decryption failed: {e}")
                all_valid = False
    
    # Check for template files (at least one)
    template_files = list(config_dir.glob("[0-9]*.enc"))
    if template_files:
        print(f"   ✅ {len(template_files)} template files found:")
        for t in template_files:
            print(f"      - {t.name} ({t.stat().st_size} bytes)")
    else:
        print(f"   ❌ No template files found! (.enc files like 100.enc, 200.enc)")
        all_valid = False
    
    return all_valid


def setup():
    """Initialize encrypted configuration using ENCRYPTION_KEY from .env."""
    print("\n🔐 Initializing encrypted configuration...")
    
    # Get the encryption key
    key_str = os.getenv('ENCRYPTION_KEY')
    
    if not key_str:
        print("\n❌ ENCRYPTION_KEY not found in .env")
        print("   Generating new encryption key...")
        key = Fernet.generate_key()
        key_str = key.decode()
        
        env_path = project_root / ".env"
        if env_path.exists():
            with open(env_path, 'r') as f:
                content = f.read()
            if 'ENCRYPTION_KEY' not in content:
                with open(env_path, 'a') as f:
                    f.write(f"\n# Encryption Key\n")
                    f.write(f"ENCRYPTION_KEY={key_str}\n")
                print(f"   ✅ Added ENCRYPTION_KEY to {env_path}")
            else:
                with open(env_path, 'r') as f:
                    content = f.read()
                content = re.sub(r'ENCRYPTION_KEY=.*', f'ENCRYPTION_KEY={key_str}', content)
                with open(env_path, 'w') as f:
                    f.write(content)
                print(f"   ✅ Updated ENCRYPTION_KEY in {env_path}")
        else:
            with open(env_path, 'w') as f:
                f.write(f"# Encryption Key\n")
                f.write(f"ENCRYPTION_KEY={key_str}\n")
            print(f"   ✅ Created {env_path} with ENCRYPTION_KEY")
    else:
        key = key_str.encode()
        print(f"🔑 Using existing ENCRYPTION_KEY from .env: {key_str[:20]}...")
    
    # Validate encryption key
    print("\n🔍 Validating encryption key...")
    if not validate_encryption_key(key):
        print("❌ Encryption key validation failed")
        sys.exit(1)
    print("   ✅ Encryption key is valid")
    
    config_dir = project_root / "config"
    cipher = Fernet(key)
    
    # ✅ Step 1: Check for required source files
    print("\n🔍 Checking for required source files...")
    
    categories_yaml_path = config_dir / "categories.yaml"
    if not categories_yaml_path.exists():
        print(f"\n❌ ERROR: categories.yaml not found at: {categories_yaml_path}")
        print(f"   This file is REQUIRED to generate categories.enc.")
        print(f"   Please ensure config/categories.yaml exists with your 26 categories.")
        sys.exit(1)
    print(f"   ✅ categories.yaml found ({categories_yaml_path.stat().st_size} bytes)")
    
    prompt_new_path = config_dir / "prompt_new.txt"
    if not prompt_new_path.exists():
        print(f"\n❌ ERROR: prompt_new.txt not found at: {prompt_new_path}")
        print(f"   This file is REQUIRED to generate fallback.enc.")
        print(f"   Please ensure config/prompt_new.txt exists.")
        sys.exit(1)
    print(f"   ✅ prompt_new.txt found ({prompt_new_path.stat().st_size} bytes)")
    
    # ✅ Step 2: Delete old encrypted files
    print(f"\n🗑️  Removing old encrypted files...")
    
    for enc_file in config_dir.glob("*.enc"):
        print(f"   Removing: {enc_file.name}")
        enc_file.unlink()
    
    print("   ✅ Old files removed")
    
    # Make sure config directory exists
    config_dir.mkdir(parents=True, exist_ok=True)
    
    # ✅ Step 3: Encrypt categories.yaml → categories.enc
    print(f"\n📝 Encrypting categories...")
    if not encrypt_categories_yaml(cipher, config_dir):
        print("\n❌ Failed to encrypt categories. Exiting.")
        sys.exit(1)
    
    # ✅ Step 4: Encrypt prompt_new.txt → fallback.enc
    print(f"\n📝 Encrypting fallback prompt...")
    if not encrypt_fallback_prompt(cipher, config_dir):
        print("\n❌ Failed to encrypt fallback prompt. Exiting.")
        sys.exit(1)
    
    # ✅ Step 5: Create default templates
    print(f"\n📝 Creating default templates...")
    if not create_default_templates(cipher, config_dir):
        print("\n❌ Failed to create templates. Exiting.")
        sys.exit(1)
    
    # ✅ Step 6: Create lookup.enc with example mappings
    print(f"\n📝 Creating lookup.enc with mappings...")
    mappings = {
        "chase.com": "200",
        "td.com": "100",
        "americanexpress.com": "300",
        "amex.com": "300",
        "wellsfargo.com": "400",
        "citi.com": "500",
        "bankofamerica.com": "600",
        "capitalone.com": "700",
    }
    
    lookup_path = config_dir / "lookup.enc"
    json_data = json.dumps(mappings, indent=2)
    encrypted = cipher.encrypt(json_data.encode('utf-8'))
    with open(lookup_path, 'wb') as f:
        f.write(encrypted)
    print(f"   ✅ Created lookup.enc ({len(encrypted)} bytes) with {len(mappings)} mappings")
    for domain, template_id in mappings.items():
        print(f"      {domain} → {template_id}")
    
    # ✅ Step 7: Validate all encrypted files
    if not validate_all_encrypted_files(config_dir, cipher):
        print("\n❌ VALIDATION FAILED! Some files are missing or invalid.")
        print("   Please check the errors above.")
        sys.exit(1)
    
    # Get stats
    print("\n" + "="*60)
    print("📊 INITIALIZATION COMPLETE")
    print("="*60)
    
    print(f"\n📁 Configuration directory: {config_dir}")
    print(f"\n📝 Files created:")
    for file in sorted(config_dir.glob("*.enc")):
        size = file.stat().st_size
        print(f"   - {file.name} ({size} bytes)")
    
    # Verify categories.enc
    print("\n🔍 Verifying categories.enc...")
    try:
        with open(config_dir / "categories.enc", 'rb') as f:
            encrypted_data = f.read()
        decrypted = cipher.decrypt(encrypted_data)
        content = decrypted.decode('utf-8')
        data = yaml.safe_load(content)
        num_categories = len(data.get('categories', {}))
        print(f"   ✅ categories.enc has {num_categories} categories")
    except Exception as e:
        print(f"   ❌ Failed to verify categories.enc: {e}")
    
    # Verify fallback.enc
    print("\n🔍 Verifying fallback.enc...")
    try:
        with open(config_dir / "fallback.enc", 'rb') as f:
            encrypted_data = f.read()
        decrypted = cipher.decrypt(encrypted_data)
        content = decrypted.decode('utf-8')
        lines = len(content.splitlines())
        print(f"   ✅ fallback.enc has {lines} lines, {len(content)} chars")
    except Exception as e:
        print(f"   ❌ Failed to verify fallback.enc: {e}")
    
    # Verify templates
    print("\n🔍 Verifying templates...")
    template_files = list(config_dir.glob("[0-9]*.enc"))
    if template_files:
        print(f"   ✅ {len(template_files)} template files:")
        for t in sorted(template_files):
            try:
                with open(t, 'rb') as f:
                    encrypted_data = f.read()
                decrypted = cipher.decrypt(encrypted_data)
                data = json.loads(decrypted.decode('utf-8'))
                print(f"      - {t.name}: {data.get('name', 'Unknown')} ({len(encrypted_data)} bytes)")
            except Exception as e:
                print(f"      ❌ {t.name}: Invalid")
    else:
        print(f"   ❌ No template files found!")
    
    print("\n" + "="*60)
    print("✅ ALL VALIDATION CHECKS PASSED!")
    print("="*60)


if __name__ == "__main__":
    try:
        setup()
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)