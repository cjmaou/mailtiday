#!/usr/bin/env python3
# ============================================================
# Script: reencrypt_prompts.py
# Location: ai_agent/scripts/reencrypt_prompts.py
# Purpose: Re-encrypt prompts from JSON files to .enc file
# Usage: python reencrypt_prompts.py
# ============================================================

import sys
import os
from pathlib import Path
import json
import argparse

# Add parent directory to path
parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, parent_dir)
os.chdir(parent_dir)

from cryptography.fernet import Fernet
from config.settings import get_settings


class PromptEncryptor:
    """Handle encryption/decryption of prompts."""
    
    def __init__(self):
        self.settings = get_settings()
        self.cipher = Fernet(self.settings.encryption_key.encode())
        self.prompts_file = Path('gmail/classification_prompts.enc')
        self.system_prompt_file = Path('scripts/system_prompt.json')
        self.examples_file = Path('scripts/few_shot_examples.json')
    
    def load_json(self, filepath: Path) -> dict:
        """Load JSON file."""
        if not filepath.exists():
            print(f"⚠️ File not found: {filepath}")
            return None
        try:
            with open(filepath, 'r') as f:
                return json.load(f)
        except Exception as e:
            print(f"❌ Error loading {filepath}: {e}")
            return None
    
    def save_encrypted(self, data: dict):
        """Save encrypted prompts to .enc file."""
        try:
            json_str = json.dumps(data, indent=2)
            encrypted = self.cipher.encrypt(json_str.encode())
            self.prompts_file.write_bytes(encrypted)
            print(f"✅ Encrypted prompts saved to {self.prompts_file}")
            return True
        except Exception as e:
            print(f"❌ Error saving encrypted prompts: {e}")
            return False
    
    def load_encrypted(self) -> dict:
        """Load encrypted prompts from .enc file."""
        if not self.prompts_file.exists():
            print(f"⚠️ File not found: {self.prompts_file}")
            return None
        try:
            encrypted = self.prompts_file.read_bytes()
            decrypted = self.cipher.decrypt(encrypted)
            return json.loads(decrypted)
        except Exception as e:
            print(f"❌ Error loading encrypted prompts: {e}")
            return None
    
    def reencrypt_from_json(self):
        """Re-encrypt prompts from JSON files."""
        print("=" * 70)
        print("🔐 RE-ENCRYPT PROMPTS")
        print("=" * 70)
        
        # Load system prompt
        system_data = self.load_json(self.system_prompt_file)
        if not system_data:
            print("❌ No system prompt found. Using existing...")
            # Try to load from existing .enc file
            existing = self.load_encrypted()
            if existing:
                system_prompt = existing.get('system_prompt', '')
            else:
                system_prompt = ''
        else:
            system_prompt = system_data.get('prompt', '')
        
        # Load examples
        examples = self.load_json(self.examples_file)
        if not examples:
            print("❌ No examples found. Using existing...")
            existing = self.load_encrypted()
            if existing:
                examples = existing.get('few_shot_examples', [])
            else:
                examples = []
        
        # Create combined data
        prompts_data = {
            'system_prompt': system_prompt,
            'few_shot_examples': examples
        }
        
        print(f"\n📊 Data to encrypt:")
        print(f"   System prompt: {len(system_prompt)} chars")
        print(f"   Examples: {len(examples)}")
        
        # Encrypt and save
        if self.save_encrypted(prompts_data):
            print("\n✅ Re-encryption complete!")
            self.show_stats(prompts_data)
    
    def show_stats(self, data: dict):
        """Show statistics about the prompts."""
        examples = data.get('few_shot_examples', [])
        
        print("\n📋 Example summary:")
        categories = {}
        actions = {}
        
        for ex in examples:
            output = ex.get('output', {})
            category = output.get('primary_category', 'OTHER')
            requires_action = output.get('requires_action', True)
            action = 'read' if not requires_action else 'keep'
            
            categories[category] = categories.get(category, 0) + 1
            actions[action] = actions.get(action, 0) + 1
        
        print("\n   By category:")
        for cat, count in sorted(categories.items()):
            print(f"     • {cat}: {count}")
        
        print("\n   By action:")
        for action, count in sorted(actions.items()):
            print(f"     • {action}: {count}")
    
    def export_json(self):
        """Export encrypted prompts to JSON files."""
        print("=" * 70)
        print("📤 EXPORT ENCRYPTED PROMPTS TO JSON")
        print("=" * 70)
        
        data = self.load_encrypted()
        if not data:
            print("❌ No encrypted prompts found")
            return
        
        # Save system prompt
        with open(self.system_prompt_file, 'w') as f:
            json.dump({'prompt': data.get('system_prompt', '')}, f, indent=2)
        print(f"✅ Exported system prompt to {self.system_prompt_file}")
        
        # Save examples
        with open(self.examples_file, 'w') as f:
            json.dump(data.get('few_shot_examples', []), f, indent=2)
        print(f"✅ Exported examples to {self.examples_file}")
        
        self.show_stats(data)
    
    def show_diff(self):
        """Show difference between JSON and encrypted files."""
        print("=" * 70)
        print("🔍 CHECK DIFFERENCES")
        print("=" * 70)
        
        # Load JSON
        json_data = {}
        json_examples = []
        
        system_data = self.load_json(self.system_prompt_file)
        if system_data:
            json_data['system_prompt'] = system_data.get('prompt', '')
        
        examples_data = self.load_json(self.examples_file)
        if examples_data:
            json_examples = examples_data
        
        # Load encrypted
        enc_data = self.load_encrypted()
        enc_examples = enc_data.get('few_shot_examples', []) if enc_data else []
        
        print(f"\n📊 Comparison:")
        print(f"   JSON examples: {len(json_examples)}")
        print(f"   Encrypted examples: {len(enc_examples)}")
        
        if len(json_examples) != len(enc_examples):
            print(f"\n⚠️ Mismatch: {len(json_examples)} vs {len(enc_examples)}")
            print("   Run 'python reencrypt_prompts.py' to sync")
        else:
            print("\n✅ Counts match")
    
    def add_example(self, subject, from_addr, body, category, subcategory, 
                    priority, requires_action, reason):
        """Add a new example and re-encrypt."""
        print("=" * 70)
        print("➕ ADD EXAMPLE AND RE-ENCRYPT")
        print("=" * 70)
        
        # Load existing examples
        examples = self.load_json(self.examples_file)
        if not examples:
            examples = []
        
        # Add new example
        new_example = {
            'email': {
                'subject': subject,
                'from': from_addr,
                'body': body
            },
            'output': {
                'primary_category': category,
                'subcategory': subcategory,
                'priority': priority,
                'requires_action': requires_action,
                'reason': reason
            }
        }
        
        examples.append(new_example)
        
        # Save to JSON
        with open(self.examples_file, 'w') as f:
            json.dump(examples, f, indent=2)
        print(f"✅ Added example to {self.examples_file}")
        
        # Re-encrypt
        self.reencrypt_from_json()


def main():
    parser = argparse.ArgumentParser(description='Re-encrypt prompts from JSON files')
    parser.add_argument('--reencrypt', action='store_true', 
                        help='Re-encrypt from JSON files to .enc')
    parser.add_argument('--export', action='store_true',
                        help='Export from .enc to JSON files')
    parser.add_argument('--diff', action='store_true',
                        help='Show differences between JSON and .enc')
    parser.add_argument('--add-example', action='store_true',
                        help='Add a new example and re-encrypt')
    parser.add_argument('--subject', help='Email subject')
    parser.add_argument('--from', dest='from_addr', help='Email sender')
    parser.add_argument('--body', help='Email body')
    parser.add_argument('--category', default='OTHER', help='Primary category')
    parser.add_argument('--subcategory', default='uncategorized', help='Subcategory')
    parser.add_argument('--priority', default='low', help='Priority (high/medium/low)')
    parser.add_argument('--requires-action', default='false', help='true/false')
    parser.add_argument('--reason', help='Reason for classification')
    
    args = parser.parse_args()
    
    encryptor = PromptEncryptor()
    
    if args.add_example:
        if not all([args.subject, args.from_addr, args.body, args.reason]):
            print("❌ Please provide: --subject, --from, --body, --reason")
            return
        requires_action = args.requires_action.lower() == 'true'
        encryptor.add_example(
            subject=args.subject,
            from_addr=args.from_addr,
            body=args.body,
            category=args.category,
            subcategory=args.subcategory,
            priority=args.priority,
            requires_action=requires_action,
            reason=args.reason
        )
    elif args.export:
        encryptor.export_json()
    elif args.diff:
        encryptor.show_diff()
    elif args.reencrypt or args.reencrypt is None:
        encryptor.reencrypt_from_json()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
