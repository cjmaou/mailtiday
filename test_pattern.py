#!/usr/bin/env python3
from __future__ import annotations
import sys
sys.path.insert(0, '/home/john/myrepo/ai_agent')

from pathlib import Path
import json
from cryptography.fernet import Fernet
from gmail.settings import get_settings

# The email content
email_content = """Check your email reminders for important updates and recycling and composting tips. For more information about the Blue, Black and Green Cart programs visit Calgary.ca/waste.

The following will be picked up on Wed, Jun 17, 2026:

Green Cart - Food & Yard Waste
Use your green cart for food scraps (including meat, bones, and dairy), yard waste and soiled papers like napkins and facial tissues. View a complete list of acceptable items.

Blue Cart - Recycling
Use your blue cart for paper and cardboard, food cans, plastic containers and glass jars. Put your recyclables loose in your blue cart. Do not put them in garbage or blue recycling bags"""

def load_prompts():
    settings = get_settings()
    cipher = Fernet(settings.encryption_key.encode())
    
    prompts_file = Path('gmail/classification_prompts.enc')
    if prompts_file.exists():
        encrypted = prompts_file.read_bytes()
        decrypted = cipher.decrypt(encrypted)
        return json.loads(decrypted)
    return None

def check_patterns(email_text, prompts_data):
    email_lower = email_text.lower()
    matches = []
    
    for prompt in prompts_data.get('prompts', []):
        for pattern in prompt.get('patterns', []):
            if pattern.lower() in email_lower:
                matches.append({
                    'prompt_id': prompt.get('id'),
                    'prompt_name': prompt.get('name'),
                    'pattern': pattern,
                    'action': prompt.get('action'),
                    'priority': prompt.get('priority')
                })
    
    return sorted(matches, key=lambda x: x['priority'])

prompts_data = load_prompts()
if prompts_data:
    print(f"Total prompts loaded: {len(prompts_data.get('prompts', []))}")
    matches = check_patterns(email_content, prompts_data)
    
    if matches:
        print(f"\n✅ Found {len(matches)} matching patterns:\n")
        for m in matches:
            print(f"  - Prompt: {m['prompt_name']} (ID: {m['prompt_id']})")
            print(f"    Pattern: '{m['pattern']}'")
            print(f"    Action: {m['action']}")
            print(f"    Priority: {m['priority']}")
            print()
        
        # Show which rule would be applied (highest priority = lowest number)
        best_match = matches[0]
        print("🔴 RULE THAT WILL BE APPLIED:")
        print(f"  Prompt: {best_match['prompt_name']}")
        print(f"  Pattern: '{best_match['pattern']}'")
        print(f"  Action: {best_match['action']}")
        if best_match['action'] == 'mark_read':
            print("  ⚠️ This will MARK AS READ")
        elif best_match['action'] == 'keep_unread':
            print("  ✅ This will KEEP UNREAD")
    else:
        print("\n❌ No patterns matched this email")
        print("   This means the email might be processed by default logic.")
else:
    print("❌ Could not load prompts - check if the file exists")
