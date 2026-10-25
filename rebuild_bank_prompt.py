#!/usr/bin/env python3
from __future__ import annotations
# rebuild_bank_prompts.py
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pathlib import Path
import json
from cryptography.fernet import Fernet
from datetime import datetime
import yaml
import shutil

# Complete bank mapping with all banks
BANK_MAPPING = {
    # US Banks
    "chase.com": "200",
    "td.com": "100",
    "americanexpress.com": "300",
    "amex.com": "300",
    "wellsfargo.com": "400",
    "citi.com": "500",
    "bankofamerica.com": "600",
    "capitalone.com": "700",
    
    # Canada Banks
    "rbc.com": "800",
    "rbcroyalbank.com": "800",
    "royalbank.com": "800",
    "americanexpress.ca": "900",
    "amex.ca": "900",
}

# Load categories from yaml
def load_categories():
    """Load categories from categories.yaml"""
    yaml_file = Path("config/categories.yaml")
    if yaml_file.exists():
        with open(yaml_file, 'r') as f:
            return yaml.safe_load(f)
    return None

categories_data = load_categories()
if categories_data:
    print(f"✅ Loaded categories from config/categories.yaml")
else:
    print("⚠️ Could not load categories.yaml, using defaults")
    categories_data = {
        "categories": {
            "FINANCE_TRANSACTION": {"default_action": "GENERATE", "is_purchase": True},
            "ORDER_CONFIRMATION": {"default_action": "GENERATE", "is_purchase": True},
            "RETURNS_REFUNDS": {"default_action": "GENERATE", "is_purchase": True},
            "FINANCE_STATEMENT": {"default_action": "READ", "is_purchase": False},
            "FINANCE_BILL_DUE": {"default_action": "KEEP", "is_purchase": False},
            "ACCOUNT_SECURITY": {"default_action": "KEEP", "is_purchase": False}
        }
    }

# Complete bank prompts data
BANK_PROMPTS = {
    "100": {  # TD Bank (US & Canada)
        "id": 100,
        "name": "TD Bank",
        "bank": "TD Bank",
        "domain": "td.com",
        "country": "US/Canada",
        "category": "FINANCE_TRANSACTION",
        "action": "GENERATE",
        "priority": 100,
        "patterns": [
            "td bank",
            "td canada trust",
            "td credit card",
            "td visa",
            "td mastercard",
            "td purchase",
            "td transaction",
            "td alert",
            "td online banking",
            "td account activity",
            "td payment",
            "td charge",
            "td debit",
            "td deposit",
            "td withdrawal",
            "td bank canada",
            "td canada",
            "td ameritrade",
            "td securities",
            "td banking",
            "td checking",
            "td savings",
            "td credit"
        ],
        "description": "TD Bank purchase and transaction notifications (US & Canada)"
    },
    
    "200": {  # Chase Bank (US)
        "id": 200,
        "name": "Chase Bank",
        "bank": "Chase Bank",
        "domain": "chase.com",
        "country": "US",
        "category": "FINANCE_TRANSACTION",
        "action": "GENERATE",
        "priority": 200,
        "patterns": [
            "chase bank",
            "chase credit card",
            "chase visa",
            "chase mastercard",
            "chase purchase",
            "chase transaction",
            "chase alert",
            "chase online",
            "chase account",
            "chase payment",
            "chase charge",
            "chase sapphire",
            "chase freedom",
            "chase debit",
            "chase deposit",
            "chase bank usa",
            "chase checking",
            "chase savings",
            "chase credit",
            "jpmorgan chase"
        ],
        "description": "Chase Bank purchase and transaction notifications (US)"
    },
    
    "300": {  # American Express (US)
        "id": 300,
        "name": "American Express US",
        "bank": "American Express",
        "domain": "americanexpress.com, amex.com",
        "country": "US",
        "category": "FINANCE_TRANSACTION",
        "action": "GENERATE",
        "priority": 300,
        "patterns": [
            "american express",
            "amex",
            "amex credit card",
            "american express card",
            "amex purchase",
            "american express purchase",
            "amex transaction",
            "american express transaction",
            "amex alert",
            "amex online",
            "amex account",
            "amex payment",
            "amex charge",
            "amex gold",
            "amex platinum",
            "american express gold",
            "american express platinum",
            "amex debit",
            "american express usa",
            "amex credit",
            "amex checking",
            "amex savings",
            "american express credit"
        ],
        "description": "American Express purchase and transaction notifications (US)"
    },
    
    "400": {  # Wells Fargo (US)
        "id": 400,
        "name": "Wells Fargo",
        "bank": "Wells Fargo",
        "domain": "wellsfargo.com",
        "country": "US",
        "category": "FINANCE_TRANSACTION",
        "action": "GENERATE",
        "priority": 400,
        "patterns": [
            "wells fargo",
            "wells fargo bank",
            "wells fargo credit card",
            "wells fargo visa",
            "wells fargo purchase",
            "wells fargo transaction",
            "wells fargo alert",
            "wells fargo online",
            "wells fargo account",
            "wells fargo payment",
            "wells fargo charge",
            "wells fargo debit",
            "wells fargo checking",
            "wells fargo savings",
            "wells fargo credit",
            "wells fargo banking"
        ],
        "description": "Wells Fargo purchase and transaction notifications (US)"
    },
    
    "500": {  # Citi Bank (US)
        "id": 500,
        "name": "Citi Bank",
        "bank": "Citi Bank",
        "domain": "citi.com",
        "country": "US",
        "category": "FINANCE_TRANSACTION",
        "action": "GENERATE",
        "priority": 500,
        "patterns": [
            "citi bank",
            "citibank",
            "citi credit card",
            "citibank credit card",
            "citi visa",
            "citi mastercard",
            "citi purchase",
            "citi transaction",
            "citi alert",
            "citi online",
            "citi account",
            "citi payment",
            "citi charge",
            "citi double cash",
            "citi custom cash",
            "citi debit",
            "citi checking",
            "citi savings",
            "citi credit",
            "citi banking"
        ],
        "description": "Citi Bank purchase and transaction notifications (US)"
    },
    
    "600": {  # Bank of America (US)
        "id": 600,
        "name": "Bank of America",
        "bank": "Bank of America",
        "domain": "bankofamerica.com",
        "country": "US",
        "category": "FINANCE_TRANSACTION",
        "action": "GENERATE",
        "priority": 600,
        "patterns": [
            "bank of america",
            "bofa",
            "bank of america credit card",
            "bofa credit card",
            "bank of america visa",
            "bank of america mastercard",
            "bank of america purchase",
            "bank of america transaction",
            "bank of america alert",
            "bank of america online",
            "bank of america account",
            "bank of america payment",
            "bank of america charge",
            "bank of america debit",
            "bofa checking",
            "bofa savings",
            "bank of america credit",
            "bofa banking"
        ],
        "description": "Bank of America purchase and transaction notifications (US)"
    },
    
    "700": {  # Capital One US
        "id": 700,
        "name": "Capital One US",
        "bank": "Capital One",
        "domain": "capitalone.com",
        "country": "US",
        "category": "FINANCE_TRANSACTION",
        "action": "GENERATE",
        "priority": 700,
        "patterns": [
            "capital one",
            "capital one credit card",
            "capital one visa",
            "capital one mastercard",
            "capital one purchase",
            "capital one transaction",
            "capital one alert",
            "capital one online",
            "capital one account",
            "capital one payment",
            "capital one charge",
            "capital one quicksilver",
            "capital one venture",
            "capital one savor",
            "capital one debit",
            "capital one usa",
            "capitalone.com",
            "capital one checking",
            "capital one savings",
            "capital one credit",
            "capital one banking",
            "capital one 360"
        ],
        "description": "Capital One purchase and transaction notifications (US)"
    },
    
    "800": {  # RBC Royal Bank (Canada)
        "id": 800,
        "name": "RBC Royal Bank",
        "bank": "RBC Royal Bank",
        "domain": "rbc.com, rbcroyalbank.com, royalbank.com",
        "country": "Canada",
        "category": "FINANCE_TRANSACTION",
        "action": "GENERATE",
        "priority": 800,
        "patterns": [
            "rbc",
            "rbc bank",
            "rbc royal bank",
            "royal bank of canada",
            "rbc credit card",
            "rbc visa",
            "rbc mastercard",
            "rbc purchase",
            "rbc transaction",
            "rbc alert",
            "rbc online banking",
            "rbc account",
            "rbc payment",
            "rbc charge",
            "rbc debit",
            "rbc deposit",
            "rbc canada",
            "royal bank",
            "rbc royal bank canada",
            "rbc checking",
            "rbc savings",
            "rbc credit",
            "rbc banking",
            "rbc rewards"
        ],
        "description": "RBC Royal Bank purchase and transaction notifications (Canada)"
    },
    
    "900": {  # American Express Canada
        "id": 900,
        "name": "American Express Canada",
        "bank": "American Express",
        "domain": "americanexpress.ca, amex.ca",
        "country": "Canada",
        "category": "FINANCE_TRANSACTION",
        "action": "GENERATE",
        "priority": 900,
        "patterns": [
            "american express canada",
            "amex canada",
            "amex credit card canada",
            "american express card canada",
            "amex purchase canada",
            "american express purchase canada",
            "amex transaction canada",
            "american express transaction canada",
            "amex alert canada",
            "amex online canada",
            "amex account canada",
            "amex payment canada",
            "amex charge canada",
            "amex gold canada",
            "amex platinum canada",
            "american express gold canada",
            "american express platinum canada",
            "amex canada",
            "americanexpress.ca",
            "amex credit canada",
            "american express credit canada",
            "amex rewards canada"
        ],
        "description": "American Express purchase and transaction notifications (Canada)"
    }
}

# Additional common patterns for all banks
COMMON_PATTERNS = [
    "purchase", "transaction", "charge", "payment", "debit", "credit",
    "authorization", "pending", "posted", "merchant", "amount",
    "balance", "available credit", "card purchase", "online purchase",
    "statement", "account activity", "transaction alert"
]

def get_encryption_key():
    """Get or generate encryption key"""
    key_file = Path("config/encryption.key")
    if key_file.exists():
        return key_file.read_text().strip()
    
    key = os.getenv("ENCRYPTION_KEY")
    if key:
        return key
    
    # Generate new key
    key = Fernet.generate_key().decode()
    Path("config").mkdir(exist_ok=True)
    key_file.write_text(key)
    print(f"🔑 Generated new encryption key: {key_file}")
    return key

def create_bank_prompt(bank_id, bank_data):
    """Create a complete prompt structure for a bank"""
    # Combine bank-specific patterns with common patterns
    all_patterns = bank_data.get('patterns', []).copy()
    all_patterns.extend(COMMON_PATTERNS)
    
    # Get the category from categories.yaml
    category = bank_data.get('category', 'FINANCE_TRANSACTION')
    category_info = categories_data.get('categories', {}).get(category, {})
    
    # Get action from categories.yaml
    action = category_info.get('default_action', 'GENERATE')
    
    return {
        "id": bank_data.get('id'),
        "name": bank_data.get('name'),
        "bank": bank_data.get('bank'),
        "domain": bank_data.get('domain'),
        "country": bank_data.get('country', 'US'),
        "category": category,
        "action": action,
        "priority": bank_data.get('priority'),
        "description": bank_data.get('description', ''),
        "patterns": sorted(list(set(all_patterns))),  # Remove duplicates and sort
        "is_purchase": category_info.get('is_purchase', True),
        "created": datetime.now().isoformat(),
        "version": "2.0"
    }

def backup_existing_files():
    """Backup existing config files before rebuilding"""
    backup_dir = Path("config/backup_" + datetime.now().strftime("%Y%m%d_%H%M%S"))
    backup_dir.mkdir(exist_ok=True)
    
    for file in Path("config").glob("*.enc"):
        if file.name != "encryption.key":  # Don't backup the key
            shutil.copy2(file, backup_dir / file.name)
            print(f"📦 Backed up: {file.name} -> {backup_dir / file.name}")
    
    return backup_dir

def encrypt_prompt_file(bank_id, prompt_data):
    """Encrypt and save a prompt file"""
    try:
        key = get_encryption_key()
        cipher = Fernet(key.encode())
        
        # Create config directory if it doesn't exist
        Path("config").mkdir(exist_ok=True)
        
        # Create the prompt data structure
        prompt_structure = {
            "prompts": [prompt_data]
        }
        
        # Encrypt
        encrypted = cipher.encrypt(json.dumps(prompt_structure).encode())
        
        # Save as {bank_id}.enc
        filename = f"config/{bank_id}.enc"
        Path(filename).write_bytes(encrypted)
        
        # Also save a readable JSON version for reference
        json_filename = f"config/{bank_id}.json"
        with open(json_filename, 'w') as f:
            json.dump(prompt_structure, f, indent=2)
        
        print(f"✅ Created {filename} ({prompt_data.get('name')} - {prompt_data.get('country')})")
        return True
    except Exception as e:
        print(f"❌ Error creating prompt for {bank_id}: {e}")
        return False

def create_lookup_file():
    """Create the lookup.enc file that maps domains to bank IDs"""
    lookup_data = {}
    for domain, bank_id in BANK_MAPPING.items():
        lookup_data[domain] = int(bank_id)
    
    try:
        key = get_encryption_key()
        cipher = Fernet(key.encode())
        
        encrypted = cipher.encrypt(json.dumps(lookup_data).encode())
        Path("config/lookup.enc").write_bytes(encrypted)
        
        # Also save readable version
        with open("config/lookup.json", 'w') as f:
            json.dump(lookup_data, f, indent=2)
        
        print(f"✅ Created config/lookup.enc")
        print(f"✅ Created config/lookup.json (readable version)")
        return True
    except Exception as e:
        print(f"❌ Error creating lookup.enc: {e}")
        return False

def create_fallback_prompt():
    """Create a fallback prompt for unknown banks"""
    fallback_data = {
        "prompts": [
            {
                "id": 999,
                "name": "Unknown Bank",
                "category": "FINANCE_TRANSACTION",
                "action": "GENERATE",
                "priority": 999,
                "description": "Fallback for unknown banks",
                "patterns": [
                    "credit card", "debit card", "purchase", "transaction",
                    "payment", "charge", "bank", "financial", "card ending",
                    "merchant", "amount", "authorization", "pending",
                    "posted", "balance", "statement"
                ],
                "is_purchase": True,
                "created": datetime.now().isoformat(),
                "version": "2.0"
            }
        ]
    }
    
    try:
        key = get_encryption_key()
        cipher = Fernet(key.encode())
        
        encrypted = cipher.encrypt(json.dumps(fallback_data).encode())
        Path("config/fallback.enc").write_bytes(encrypted)
        
        with open("config/fallback.json", 'w') as f:
            json.dump(fallback_data, f, indent=2)
        
        print(f"✅ Created config/fallback.enc")
        print(f"✅ Created config/fallback.json (readable version)")
        return True
    except Exception as e:
        print(f"❌ Error creating fallback.enc: {e}")
        return False

def create_special_prompts():
    """Create additional prompts for statement, bill, and security emails"""
    special_prompts = {
        "prompts": [
            {
                "id": 150,
                "name": "Bank Statement",
                "category": "FINANCE_STATEMENT",
                "action": "READ",
                "priority": 50,
                "description": "Monthly bank statements",
                "patterns": [
                    "monthly statement", "account statement", "statement available",
                    "your statement", "e-statement", "paperless statement",
                    "statement notification", "billing statement", "statement ready",
                    "view your statement", "new statement", "statement summary"
                ],
                "is_purchase": False,
                "created": datetime.now().isoformat(),
                "version": "2.0"
            },
            {
                "id": 160,
                "name": "Bill Due",
                "category": "FINANCE_BILL_DUE",
                "action": "KEEP",
                "priority": 40,
                "description": "Bills requiring payment",
                "patterns": [
                    "payment due", "bill due", "overdue", "late payment",
                    "please pay", "amount due", "minimum payment due",
                    "pay your bill", "due date", "payment reminder",
                    "payment overdue", "bill reminder", "payment required"
                ],
                "is_purchase": False,
                "created": datetime.now().isoformat(),
                "version": "2.0"
            },
            {
                "id": 170,
                "name": "Security Alert",
                "category": "ACCOUNT_SECURITY",
                "action": "KEEP",
                "priority": 10,
                "description": "Security alerts requiring attention",
                "patterns": [
                    "security alert", "fraud alert", "suspicious activity",
                    "unusual transaction", "account security", "unauthorized",
                    "verify your identity", "security notification",
                    "fraud detection", "suspicious login", "security breach",
                    "account compromise", "security warning"
                ],
                "is_purchase": False,
                "created": datetime.now().isoformat(),
                "version": "2.0"
            }
        ]
    }
    
    try:
        key = get_encryption_key()
        cipher = Fernet(key.encode())
        
        encrypted = cipher.encrypt(json.dumps(special_prompts).encode())
        Path("config/special_prompts.enc").write_bytes(encrypted)
        
        with open("config/special_prompts.json", 'w') as f:
            json.dump(special_prompts, f, indent=2)
        
        print(f"✅ Created config/special_prompts.enc")
        print(f"✅ Created config/special_prompts.json (readable version)")
        return True
    except Exception as e:
        print(f"❌ Error creating special_prompts.enc: {e}")
        return False

def display_summary():
    """Display summary of created files"""
    print("\n" + "=" * 80)
    print("📊 REBUILT BANK PROMPTS SUMMARY")
    print("=" * 80)
    
    print("\n📁 Bank Prompt Files:")
    print("   ID  | Bank Name               | Country  | Category              | Patterns")
    print("   " + "-" * 80)
    for bank_id in sorted(BANK_MAPPING.values(), key=lambda x: int(x)):
        if bank_id in BANK_PROMPTS:
            data = BANK_PROMPTS[bank_id]
            filename = f"config/{bank_id}.enc"
            json_file = f"config/{bank_id}.json"
            if Path(filename).exists():
                size = Path(filename).stat().st_size
                pattern_count = len(data.get('patterns', [])) + len(COMMON_PATTERNS)
                print(f"   {bank_id:3} | {data.get('name'):23} | {data.get('country', 'N/A'):8} | {data.get('category'):20} | {pattern_count:3} patterns ({size} bytes)")
            else:
                print(f"   {bank_id:3} | {data.get('name'):23} | {data.get('country', 'N/A'):8} | ❌ MISSING")
    
    print("\n📁 Lookup Files:")
    print(f"  ✅ config/lookup.enc")
    print(f"  ✅ config/lookup.json")
    print(f"  📊 {len(BANK_MAPPING)} domain mappings")
    
    print(f"\n📁 Fallback File:")
    print(f"  ✅ config/fallback.enc")
    print(f"  ✅ config/fallback.json")
    
    print(f"\n📁 Special Prompts:")
    print(f"  ✅ config/special_prompts.enc")
    print(f"  ✅ config/special_prompts.json")
    
    print(f"\n🔑 Encryption Key:")
    key_file = Path("config/encryption.key")
    if key_file.exists():
        print(f"  ✅ config/encryption.key")
        key_content = key_file.read_text().strip()
        print(f"  📝 Key: {key_content[:20]}...{key_content[-10:]}")
    
    print("\n" + "=" * 80)

def main():
    print("=" * 80)
    print("🏦 REBUILDING ALL BANK PROMPT FILES")
    print("=" * 80)
    
    # Backup existing files
    print("\n📦 Backing up existing files...")
    backup_dir = backup_existing_files()
    print(f"✅ Backed up to: {backup_dir}")
    
    print("\n📋 Banks to rebuild:")
    print("   ID  | Bank               | Country | Domains")
    print("   " + "-" * 60)
    unique_banks = {}
    for domain, bank_id in BANK_MAPPING.items():
        if bank_id not in unique_banks and bank_id in BANK_PROMPTS:
            data = BANK_PROMPTS[bank_id]
            unique_banks[bank_id] = data
            print(f"   {bank_id:3} | {data.get('name'):18} | {data.get('country', 'N/A'):8} | {domain}")
    
    print("\n" + "-" * 80)
    
    # Create prompt files for each bank
    print("\n🔨 Generating prompt files...")
    success_count = 0
    for domain, bank_id in BANK_MAPPING.items():
        if bank_id in BANK_PROMPTS:
            bank_data = BANK_PROMPTS[bank_id]
            prompt_data = create_bank_prompt(bank_id, bank_data)
            if encrypt_prompt_file(bank_id, prompt_data):
                success_count += 1
        else:
            print(f"⚠️ No prompt data for bank ID: {bank_id}")
    
    # Create lookup file
    print("\n🔨 Generating lookup file...")
    create_lookup_file()
    
    # Create fallback prompt
    print("\n🔨 Generating fallback prompt...")
    create_fallback_prompt()
    
    # Create special prompts
    print("\n🔨 Generating special prompts...")
    create_special_prompts()
    
    # Display summary
    display_summary()
    
    print(f"\n✅ Successfully rebuilt {success_count} bank prompt files")
    print(f"📊 Total banks configured: {len(BANK_MAPPING)} unique domains")
    print(f"🏦 Total unique banks: {len(set(BANK_MAPPING.values()))}")
    print(f"💾 Backup saved to: {backup_dir}")
    print("=" * 80)

if __name__ == "__main__":
    main()