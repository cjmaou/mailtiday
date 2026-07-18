#!/usr/bin/env python3
# scripts/init_config.py
"""Initialize encrypted configuration files using ENCRYPTION_KEY from the Vault."""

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

# ✅ Targeted Import from your local utils structure
try:
    from utils.secrets_vault import get_secret
    print("✅ utils.secrets_vault imported successfully")
except ImportError:
    try:
        import utils.secrets_vault as vault
        # Dynamic inspection fallback if the main.py function signature varies
        func_resolved = None
        for attr in ['get_vault_secret', 'read_secret', 'get_key', 'get_secret', 'get']:
            if hasattr(vault, attr):
                func_resolved = getattr(vault, attr)
                break
        if func_resolved is None:
            raise AttributeError("Could not identify explicit getter function inside secrets_vault.py")
        
        def get_secret(key_name):
            return func_resolved(key_name)
        print(f"✅ utils.secrets_vault resolved via fallback function binding")
    except ImportError as e:
        print(f"❌ Failed to import Vault module from your utils directory: {e}")
        print(f"   Looking for: {project_root / 'utils' / 'secrets_vault.py'}")
        sys.exit(1)

# ✅ Import from gmail/ (not config/ or src/)
try:
    from gmail.prompt_manager import init_prompt_manager, get_prompt_manager
    print("✅ gmail.prompt_manager imported")
except ImportError as e:
    print(f"❌ Failed to import gmail.prompt_manager: {e}")
    sys.exit(1)

from dotenv import load_dotenv

# Load .env from project root for optional diagnostic overrides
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
        return False
    
    try:
        with open(categories_yaml_path, 'r') as f:
            yaml_content = f.read()
        
        print(f"\n   📝 Found categories.yaml: {len(yaml_content)} chars")
        
        try:
            data = yaml.safe_load(yaml_content)
            num_categories = len(data.get('categories', {}))
            print(f"   ✅ Valid YAML with {num_categories} categories")
        except yaml.YAMLError as e:
            print(f"   ❌ Invalid YAML: {e}")
            return False
        
        encrypted = cipher.encrypt(yaml_content.encode('utf-8'))
        with open(categories_enc_path, 'wb') as f:
            f.write(encrypted)
        
        print(f"   ✅ Created categories.enc ({len(encrypted)} bytes)")
        return True
    except Exception as e:
        print(f"\n   ❌ Failed to encrypt categories.yaml: {e}")
        return False


def regenerate_prompt_new_from_source(config_dir: Path, project_root: Path) -> bool:
    """Build config/prompt_new.txt automatically from the canonical source file."""
    env_override = os.getenv("GMAIL_PROMPT_SOURCE")
    candidates = []
    if env_override:
        candidates.append(Path(env_override).expanduser())
    candidates.append(config_dir / "gmail_prompt_update.txt")

    deprecated_path = Path.home() / "myrepo" / "prompt_manager" / "prompts" / "gmail_prompt_update.txt"
    source_path = next((p for p in candidates if p.exists()), None)

    if source_path is None and deprecated_path.exists():
        print(f"\n   ⚠️  Found gmail_prompt_update.txt at the OLD location: {deprecated_path}")
        source_path = deprecated_path

    if source_path is None:
        print(f"\n   ❌ ERROR: gmail_prompt_update.txt not found.")
        return False

    with open(source_path, 'r', encoding='utf-8') as f:
        prompt_text = f.read()

    print(f"\n   📝 Canonical source: {source_path} ({len(prompt_text)} chars, {len(prompt_text.splitlines())} lines)")

    ok, problems = validate_extraction_guidance(prompt_text)
    if not ok:
        print(f"\n   ❌ ERROR: gmail_prompt_update.txt is missing required extraction guidance:")
        for p in problems:
            print(f"      - {p}")
        return False

    prompt_new_path = config_dir / "prompt_new.txt"
    with open(prompt_new_path, 'w', encoding='utf-8') as f:
        f.write(prompt_text)

    print(f"   ✅ Regenerated {prompt_new_path} from source ({len(prompt_text)} chars)")
    return True


def validate_extraction_guidance(prompt_text: str) -> tuple:
    """Guardrail against layout extraction bugs."""
    problems = []
    lower = prompt_text.lower()

    has_date_cue = any(cue in lower for cue in ["transaction date", "posted on", "posted date"]) or ("date:" in lower and "yyyy-mm-dd" in lower)
    if not has_date_cue:
        problems.append("No date-extraction cues found.")

    has_card_cue = any(cue in lower for cue in ["ending in", "card ending", "last 4 digit", "account ending"])
    if not has_card_cue:
        problems.append("No card_last4-extraction cues found.")

    blanket_leave_blank = re.search(r'amount/vendor/date/card_last4[^.]*do not guess', lower)
    if blanket_leave_blank:
        problems.append("Found an unqualified 'amount/vendor/date/card_last4 ... do not guess' instruction.")

    return (len(problems) == 0, problems)


def encrypt_fallback_prompt(cipher, config_dir: Path) -> bool:
    """Encrypt prompt_new.txt to fallback.enc if it exists."""
    prompt_new_path = config_dir / "prompt_new.txt"
    fallback_path = config_dir / "fallback.enc"
    
    if not prompt_new_path.exists():
        print(f"\n   ❌ ERROR: prompt_new.txt not found at: {prompt_new_path}")
        return False
    
    try:
        with open(prompt_new_path, 'r') as f:
            prompt_text = f.read()
        
        print(f"\n   📝 Found prompt_new.txt: {len(prompt_text)} chars, {len(prompt_text.splitlines())} lines")
        
        rule_stats = count_rules(prompt_text)
        print(f"\n   📊 Content stats:")
        print(f"      Categories: {rule_stats['categories']}")
        print(f"      Numbered rules: {rule_stats['numbered_rules']}")
        print(f"      Lines: {rule_stats['lines']}")
        
        encrypted = cipher.encrypt(prompt_text.encode('utf-8'))
        with open(fallback_path, 'wb') as f:
            f.write(encrypted)
        
        print(f"\n   ✅ Created fallback.enc ({len(encrypted)} bytes)")
        return True
    except Exception as e:
        print(f"\n   ❌ Failed to encrypt prompt_new.txt: {e}")
        return False


def create_default_templates(cipher, config_dir: Path) -> bool:
    """Create default bank templates directly in config/."""
    print(f"\n   Creating default templates...")
    templates = {
        "100": {"name": "TD Bank", "targets": ["amount", "vendor", "date", "card_last4"], "guardrail": "Verify amount is positive"},
        "200": {"name": "Chase Bank", "targets": ["amount", "vendor", "date", "card_last4"], "guardrail": "Validate transaction date"},
        "300": {"name": "American Express", "targets": ["amount", "vendor", "date", "card_last4"], "guardrail": "Check for fraud indicators"},
        "400": {"name": "Wells Fargo", "targets": ["amount", "vendor", "date", "card_last4"], "guardrail": "Verify transaction amount"},
        "500": {"name": "Citi Bank", "targets": ["amount", "vendor", "date", "card_last4"], "guardrail": "Check for unusual patterns"},
        "600": {"name": "Bank of America", "targets": ["amount", "vendor", "date", "card_last4"], "guardrail": "Validate merchant"},
        "700": {"name": "Capital One", "targets": ["amount", "vendor", "date", "card_last4"], "guardrail": "Check for duplicate charges"}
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
            try:
                with open(file_path, 'rb') as f:
                    encrypted_data = f.read()
                cipher.decrypt(encrypted_data)
                print(f"      ✅ {filename} can be decrypted")
            except Exception as e:
                print(f"      ❌ {filename} decryption failed: {e}")
                all_valid = False
    
    template_files = list(config_dir.glob("[0-9]*.enc"))
    if template_files:
        print(f"   ✅ {len(template_files)} template files found.")
    else:
        print(f"   ❌ No template files found!")
        all_valid = False
        
    return all_valid


def setup():
    """Initialize encrypted configuration using ENCRYPTION_KEY pulled directly from the vault module."""
    print("\n🔐 Initializing encrypted configuration...")
    
    # ✅ Extracting real key from your concrete utils vault
    try:
        key_str = get_secret('ENCRYPTION_KEY')
    except Exception as vault_err:
        print(f"❌ Failed to fetch ENCRYPTION_KEY using utils.secrets_vault module: {vault_err}")
        sys.exit(1)
        
    if not key_str:
        print("\n❌ ENCRYPTION_KEY was returned empty or missing from Vault storage.")
        sys.exit(1)
        
    key = key_str.encode()
    print(f"🔑 Successfully fetched ENCRYPTION_KEY from Secrets Vault: {key_str[:6]}...************")
    
    print("\n🔍 Validating encryption key structural capability...")
    if not validate_encryption_key(key):
        print("❌ Vault Encryption key failed functionality assertion validation tests.")
        sys.exit(1)
    print("   ✅ Vault Encryption key verified cleanly")
    
    config_dir = project_root / "config"
    cipher = Fernet(key)
    
    # Step 1: Check source requirements
    print("\n🔍 Checking for required source files...")
    categories_yaml_path = config_dir / "categories.yaml"
    if not categories_yaml_path.exists():
        print(f"\n❌ ERROR: categories.yaml not found at: {categories_yaml_path}")
        sys.exit(1)
    
    print(f"\n🔄 Regenerating prompt_new.txt from canonical source...")
    if not regenerate_prompt_new_from_source(config_dir, project_root):
        print(f"\n❌ Failed to regenerate prompt_new.txt from source. Exiting.")
        sys.exit(1)
        
    # Step 2: Flush stale enc files
    print(f"\n🗑  Removing old encrypted files...")
    for enc_file in config_dir.glob("*.enc"):
        enc_file.unlink()
    print("   ✅ Stale encrypted artifacts cleared")
    
    config_dir.mkdir(parents=True, exist_ok=True)
    
    # Step 3: Compile modifications
    print(f"\n📝 Encrypting categories...")
    if not encrypt_categories_yaml(cipher, config_dir):
        sys.exit(1)
    
    print(f"\n📝 Encrypting fallback prompt...")
    if not encrypt_fallback_prompt(cipher, config_dir):
        sys.exit(1)
    
    print(f"\n📝 Creating default templates...")
    if not create_default_templates(cipher, config_dir):
        sys.exit(1)
    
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
    
    # Step 7: Final Loop Verification
    if not validate_all_encrypted_files(config_dir, cipher):
        print("\n❌ VALIDATION FAILED! Discrepancies found in compiled structure.")
        sys.exit(1)
    
    print("\n" + "="*60)
    print("✅ INITIALIZATION SECURED AND COMPILED SUCCESSFULLY VIA UTILS.SECRETS_VAULT")
    print("="*60)


if __name__ == "__main__":
    try:
        setup()
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)