#!/usr/bin/env python3
from __future__ import annotations
# ============================================================
# Script: show_prompts.py
# Location: ai_agent/scripts/show_prompts.py
# Purpose: Display and manage Gmail classification prompts
# ============================================================

import sys
import os

# Add the parent directory to path so we can import from ai_agent
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
from pathlib import Path
from cryptography.fernet import Fernet
from gmail.settings import get_settings


class PromptManager:
    """Manage Gmail classification prompts."""
    
    def __init__(self):
        self.settings = get_settings()
        self.cipher = Fernet(self.settings.encryption_key.encode())
        
        # Path to the prompts file - relative to ai_agent root
        base_dir = Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.prompts_file = base_dir / 'gmail' / 'classification_prompts.enc'
        
        # Default prompts if file doesn't exist
        self.default_prompts = {
            "prompts": [
                {
                    "id": "trade_confirmation",
                    "name": "Trade Confirmation",
                    "description": "Detect trade confirmation emails from brokers",
                    "min_match": 1,
                    "patterns": [
                        "trade confirmation",
                        "order execution",
                        "transaction confirmed",
                        "buy order",
                        "sell order",
                        "your order has been executed",
                        "trade executed",
                        "position opened",
                        "position closed"
                    ],
                    "action": "mark_read",
                    "priority": 1
                },
                {
                    "id": "receipt",
                    "name": "Receipt / Purchase",
                    "description": "Detect receipts and purchase confirmations",
                    "patterns": [
                        "receipt",
                        "purchase confirmation",
                        "your order",
                        "thank you for your purchase",
                        "invoice",
                        "payment received",
                        "order confirmation"
                    ],
                    "action": "mark_read",
                    "priority": 2
                },
                {
                    "id": "bank_statement",
                    "name": "Bank Statement",
                    "description": "Detect bank/credit card statements",
                    "min_match": 1,
                    "patterns": [
                        "statement",
                        "monthly statement",
                        "credit card statement",
                        "account statement"
                    ],
                    "action": "mark_read",
                    "priority": 3
                },
                {
                    "id": "newsletter",
                    "name": "Newsletter",
                    "description": "Detect newsletters and marketing emails",
                    "min_match": 1,
                    "patterns": [
                        "newsletter",
                        "unsubscribe",
                        "weekly digest",
                        "promotion",
                        "special offer",
                        "marketing email"
                    ],
                    "action": "mark_read",
                    "priority": 4
                },
                {
                    "id": "notification",
                    "name": "Notification",
                    "description": "Detect system notifications and alerts",
                    "min_match": 2,
                    "patterns": [
                        "notification",
                        "alert",
                        "update",
                        "system message"
                    ],
                    "action": "mark_read",
                    "priority": 5
                }
            ]
        }
        
        # Load or create prompts
        self.prompts = self._load_prompts()
    
    def _load_prompts(self):
        """Load prompts from encrypted file or create defaults."""
        if self.prompts_file.exists():
            try:
                encrypted = self.prompts_file.read_bytes()
                decrypted = self.cipher.decrypt(encrypted)
                data = json.loads(decrypted)
                print(f"✅ Loaded prompts from {self.prompts_file}")
                return data
            except Exception as e:
                print(f"⚠️ Could not decrypt prompts file: {e}")
                print("📝 Creating default prompts...")
                return self._create_default_prompts()
        else:
            print(f"📝 No prompts file found at {self.prompts_file}. Creating default prompts...")
            return self._create_default_prompts()
    
    def _create_default_prompts(self):
        """Create and save default prompts."""
        # Ensure directory exists
        self.prompts_file.parent.mkdir(parents=True, exist_ok=True)
        self.save_prompts(self.default_prompts)
        return self.default_prompts
    
    def save_prompts(self, prompts_data):
        """Save prompts to encrypted file."""
        try:
            json_str = json.dumps(prompts_data, indent=2)
            encrypted = self.cipher.encrypt(json_str.encode())
            self.prompts_file.write_bytes(encrypted)
            print(f"✅ Prompts saved to {self.prompts_file}")
            return True
        except Exception as e:
            print(f"❌ Error saving prompts: {e}")
            return False
    
    def show_prompts(self):
        """Display all prompts."""
        print('\n' + '=' * 80)
        print('📧 GMAIL CLASSIFICATION PROMPTS')
        print('=' * 80)
        print(f"\nTotal prompts: {len(self.prompts.get('prompts', []))}\n")
        
        for i, prompt in enumerate(self.prompts.get('prompts', []), 1):
            print(f"{'─' * 80}")
            print(f"#{i} - {prompt.get('name', 'Unnamed')}")
            print(f"{'─' * 80}")
            print(f"  ID:          {prompt.get('id', 'unknown')}")
            print(f"  Priority:    {prompt.get('priority', 0)}")
            print(f"  Action:      {prompt.get('action', 'read')}")
            print(f"  Description: {prompt.get('description', 'N/A')}")
            print(f"  Patterns:")
            for pattern in prompt.get('patterns', []):
                print(f"    • {pattern}")
            print()
    
    def show_summary(self):
        """Show summary statistics."""
        prompts = self.prompts.get('prompts', [])
        print('\n' + '=' * 80)
        print('📊 PROMPTS SUMMARY')
        print('=' * 80)
        print(f"\nTotal prompts: {len(prompts)}")
        
        # Group by action
        actions = {}
        for p in prompts:
            action = p.get('action', 'read')
            actions[action] = actions.get(action, 0) + 1
        
        print("\nActions:")
        for action, count in sorted(actions.items()):
            print(f"  • {action}: {count}")
        
        # Count total patterns
        total_patterns = sum(len(p.get('patterns', [])) for p in prompts)
        print(f"\nTotal patterns: {total_patterns}")
        
        # Show priorities
        print("\nPriority distribution:")
        priority_count = {}
        for p in prompts:
            priority = p.get('priority', 999)
            priority_count[priority] = priority_count.get(priority, 0) + 1
        
        for priority in sorted(priority_count.keys()):
            print(f"  • Priority {priority}: {priority_count[priority]} prompts")
    
    def add_prompt(self, name, patterns, description="", action="mark_read", priority=999):
        """Add a new prompt."""
        prompts = self.prompts.get('prompts', [])
        
        # Generate ID from name
        prompt_id = name.lower().replace(' ', '_')
        
        # Check if ID already exists
        if any(p.get('id') == prompt_id for p in prompts):
            print(f"❌ Prompt with ID '{prompt_id}' already exists")
            return False
        
        new_prompt = {
            "id": prompt_id,
            "name": name,
            "description": description,
            "patterns": patterns,
            "action": action,
            "priority": priority
        }
        
        prompts.append(new_prompt)
        self.prompts['prompts'] = prompts
        self.save_prompts(self.prompts)
        print(f"✅ Added prompt: {name}")
        return True
    
    def edit_prompt(self, prompt_id, **kwargs):
        """Edit an existing prompt."""
        prompts = self.prompts.get('prompts', [])
        found = False
        
        for prompt in prompts:
            if prompt.get('id') == prompt_id:
                for key, value in kwargs.items():
                    if key in prompt:
                        prompt[key] = value
                        found = True
                break
        
        if found:
            self.save_prompts(self.prompts)
            print(f"✅ Updated prompt: {prompt_id}")
            return True
        else:
            print(f"❌ Prompt not found: {prompt_id}")
            return False
    
    def delete_prompt(self, prompt_id):
        """Delete a prompt by ID."""
        prompts = self.prompts.get('prompts', [])
        original_count = len(prompts)
        prompts = [p for p in prompts if p.get('id') != prompt_id]
        
        if len(prompts) < original_count:
            self.prompts['prompts'] = prompts
            self.save_prompts(self.prompts)
            print(f"✅ Deleted prompt: {prompt_id}")
            return True
        else:
            print(f"❌ Prompt not found: {prompt_id}")
            return False
    
    def export_prompts(self, output_file='prompts_export.json'):
        """Export prompts to unencrypted JSON for backup."""
        # Save to ai_agent/scripts directory
        base_dir = Path(os.path.dirname(os.path.abspath(__file__)))
        output_path = base_dir / output_file
        
        try:
            with open(output_path, 'w') as f:
                json.dump(self.prompts, f, indent=2)
            print(f"✅ Prompts exported to {output_path}")
            return True
        except Exception as e:
            print(f"❌ Error exporting prompts: {e}")
            return False
    
    def import_prompts(self, input_file='prompts_export.json'):
        """Import prompts from unencrypted JSON."""
        # Read from ai_agent/scripts directory
        base_dir = Path(os.path.dirname(os.path.abspath(__file__)))
        input_path = base_dir / input_file
        
        try:
            with open(input_path, 'r') as f:
                data = json.load(f)
            self.prompts = data
            self.save_prompts(self.prompts)
            print(f"✅ Prompts imported from {input_path}")
            return True
        except Exception as e:
            print(f"❌ Error importing prompts: {e}")
            return False
    
    def get_prompt_for_editing(self, prompt_id):
        """Get a prompt for manual editing in a text editor."""
        prompts = self.prompts.get('prompts', [])
        for prompt in prompts:
            if prompt.get('id') == prompt_id:
                return prompt
        return None
    
    def edit_in_editor(self, prompt_id):
        """Open prompt in text editor for manual editing."""
        import tempfile
        import subprocess
        
        prompt = self.get_prompt_for_editing(prompt_id)
        if not prompt:
            print(f"❌ Prompt not found: {prompt_id}")
            return False
        
        # Create temp file with JSON
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            json.dump(prompt, f, indent=2)
            temp_file = f.name
        
        # Open in editor
        editor = os.environ.get('EDITOR', 'nano')
        try:
            subprocess.call([editor, temp_file])
        except Exception as e:
            print(f"❌ Error opening editor: {e}")
            return False
        
        # Read back the edited file
        try:
            with open(temp_file, 'r') as f:
                edited_prompt = json.load(f)
            
            # Update the prompt
            for key, value in edited_prompt.items():
                prompt[key] = value
            
            self.save_prompts(self.prompts)
            print(f"✅ Updated prompt: {prompt_id}")
            return True
        except Exception as e:
            print(f"❌ Error reading edited file: {e}")
            return False
        finally:
            # Clean up temp file
            try:
                os.unlink(temp_file)
            except:
                pass


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description='Manage Gmail classification prompts')
    parser.add_argument('--show', action='store_true', help='Show all prompts')
    parser.add_argument('--summary', action='store_true', help='Show summary statistics')
    parser.add_argument('--add', action='store_true', help='Add a new prompt')
    parser.add_argument('--edit', action='store_true', help='Edit a prompt')
    parser.add_argument('--edit-file', action='store_true', help='Edit a prompt in text editor')
    parser.add_argument('--delete', action='store_true', help='Delete a prompt')
    parser.add_argument('--export', action='store_true', help='Export prompts to JSON')
    parser.add_argument('--import', dest='import_prompts', action='store_true', help='Import prompts from JSON')
    parser.add_argument('--name', help='Prompt name')
    parser.add_argument('--patterns', help='Comma-separated list of patterns')
    parser.add_argument('--description', help='Prompt description')
    parser.add_argument('--action', default='mark_read', help='Action (mark_read, process, etc.)')
    parser.add_argument('--priority', type=int, default=999, help='Priority (lower = higher)')
    parser.add_argument('--id', help='Prompt ID')
    parser.add_argument('--file', default='prompts_export.json', help='Export/import filename')
    
    args = parser.parse_args()
    
    manager = PromptManager()
    
    # Handle commands
    if args.export:
        manager.export_prompts(args.file)
    elif args.import_prompts:
        manager.import_prompts(args.file)
    elif args.add:
        if not args.name or not args.patterns:
            print("❌ Please provide --name and --patterns")
            print("Example: --add --name 'MyPrompt' --patterns 'pattern1,pattern2'")
            return
        patterns = [p.strip() for p in args.patterns.split(',')]
        manager.add_prompt(
            name=args.name,
            patterns=patterns,
            description=args.description or "",
            action=args.action,
            priority=args.priority
        )
    elif args.edit:
        if not args.id:
            print("❌ Please provide --id")
            return
        kwargs = {}
        if args.name:
            kwargs['name'] = args.name
        if args.patterns:
            kwargs['patterns'] = [p.strip() for p in args.patterns.split(',')]
        if args.description:
            kwargs['description'] = args.description
        if args.action:
            kwargs['action'] = args.action
        if args.priority:
            kwargs['priority'] = args.priority
        manager.edit_prompt(args.id, **kwargs)
    elif args.edit_file:
        if not args.id:
            print("❌ Please provide --id")
            return
        manager.edit_in_editor(args.id)
    elif args.delete:
        if not args.id:
            print("❌ Please provide --id")
            return
        manager.delete_prompt(args.id)
    elif args.summary:
        manager.show_summary()
    else:  # Default: show
        manager.show_prompts()
        manager.show_summary()


if __name__ == "__main__":
    main()