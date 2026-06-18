#!/usr/bin/env python3
# ============================================================
# Script: manage_classification_prompts.py
# Location: ai_agent/scripts/manage_classification_prompts.py
# Purpose: Manage encrypted classification prompts and examples
# ============================================================

import sys
import os
from pathlib import Path
import json
import argparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cryptography.fernet import Fernet
from config.settings import get_settings


class ClassificationPromptManager:
    def __init__(self):
        self.settings = get_settings()
        self.cipher = Fernet(self.settings.encryption_key.encode())
        self.prompts_file = Path('gmail/classification_prompts.enc')
        self.data = self._load()
    
    def _load(self):
        """Load prompts from encrypted file."""
        if self.prompts_file.exists():
            try:
                encrypted = self.prompts_file.read_bytes()
                decrypted = self.cipher.decrypt(encrypted)
                return json.loads(decrypted)
            except Exception as e:
                print(f"⚠️ Could not load prompts: {e}")
                return None
        return None
    
    def _save(self):
        """Save prompts to encrypted file."""
        json_str = json.dumps(self.data, indent=2)
        encrypted = self.cipher.encrypt(json_str.encode())
        self.prompts_file.write_bytes(encrypted)
        print(f"✅ Prompts saved to {self.prompts_file}")
    
    def show_prompt(self):
        """Show the system prompt."""
        if not self.data:
            print("❌ No prompts loaded")
            return
        print("\n" + "=" * 80)
        print("📝 SYSTEM PROMPT")
        print("=" * 80)
        print(self.data.get('system_prompt', ''))
    
    def show_examples(self):
        """Show few-shot examples."""
        if not self.data:
            print("❌ No prompts loaded")
            return
        examples = self.data.get('few_shot_examples', [])
        print("\n" + "=" * 80)
        print(f"📋 FEW-SHOT EXAMPLES ({len(examples)})")
        print("=" * 80)
        for i, ex in enumerate(examples, 1):
            print(f"\n#{i}: {ex.get('email', {}).get('subject', 'No subject')}")
            print(f"  From: {ex.get('email', {}).get('from', 'Unknown')}")
            print(f"  Category: {ex.get('output', {}).get('primary_category', 'Unknown')}")
            print(f"  Action: {'keep' if ex.get('output', {}).get('requires_action', False) else 'read'}")
            print(f"  Reason: {ex.get('output', {}).get('reason', '')}")
    
    def add_example(self, subject, from_addr, body, category, subcategory, 
                    priority, requires_action, reason):
        """Add a new few-shot example."""
        if not self.data:
            self.data = {'system_prompt': '', 'few_shot_examples': []}
        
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
        
        self.data['few_shot_examples'].append(new_example)
        self._save()
        print(f"✅ Added example: {subject}")
    
    def export_json(self, output_file='classification_prompts_decrypted.json'):
        """Export prompts to unencrypted JSON."""
        if not self.data:
            print("❌ No prompts to export")
            return
        output_path = Path('scripts') / output_file
        with open(output_path, 'w') as f:
            json.dump(self.data, f, indent=2)
        print(f"✅ Exported to {output_path}")


def main():
    parser = argparse.ArgumentParser(description='Manage classification prompts')
    parser.add_argument('--show-prompt', action='store_true', help='Show system prompt')
    parser.add_argument('--show-examples', action='store_true', help='Show few-shot examples')
    parser.add_argument('--add-example', action='store_true', help='Add a new example')
    parser.add_argument('--export', action='store_true', help='Export to JSON')
    parser.add_argument('--subject', help='Email subject')
    parser.add_argument('--from', dest='from_addr', help='Email sender')
    parser.add_argument('--body', help='Email body')
    parser.add_argument('--category', default='OTHER', help='Primary category')
    parser.add_argument('--subcategory', default='uncategorized', help='Subcategory')
    parser.add_argument('--priority', default='low', help='Priority (high/medium/low)')
    parser.add_argument('--requires-action', default='false', help='true/false')
    parser.add_argument('--reason', help='Reason for classification')
    
    args = parser.parse_args()
    manager = ClassificationPromptManager()
    
    if args.show_prompt:
        manager.show_prompt()
    elif args.show_examples:
        manager.show_examples()
    elif args.add_example:
        if not all([args.subject, args.from_addr, args.body, args.reason]):
            print("❌ Please provide: --subject, --from, --body, --reason")
            return
        requires_action = args.requires_action.lower() == 'true'
        manager.add_example(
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
        manager.export_json()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
