#!/usr/bin/env python3
# ============================================================
# Script: test_email_prompts.py
# Location: ai_agent/scripts/test_email_prompts.py
# Purpose: Test which PROMPT (keyword) matches a given email
#          Uses simple substring matching with min_match threshold
# Usage: python test_email_prompts.py [options]
# ============================================================

import sys
import os
from pathlib import Path
import json
import argparse

# Add parent directory to path so we can import config
parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, parent_dir)

# IMPORTANT: Set the working directory to parent so .env is found
os.chdir(parent_dir)

from cryptography.fernet import Fernet
from config.settings import get_settings

# Default test email (city waste notification)
DEFAULT_EMAIL = """Check your email reminders for important updates and recycling and composting tips. For more information about the Blue, Black and Green Cart programs visit Calgary.ca/waste.

The following will be picked up on Wed, Jun 17, 2026:

Green Cart - Food & Yard Waste
Use your green cart for food scraps (including meat, bones, and dairy), yard waste and soiled papers like napkins and facial tissues. View a complete list of acceptable items.

Blue Cart - Recycling
Use your blue cart for paper and cardboard, food cans, plastic containers and glass jars. Put your recyclables loose in your blue cart. Do not put them in garbage or blue recycling bags"""


def load_prompts():
    """Load classification prompts from encrypted file."""
    try:
        settings = get_settings()
        key = settings.encryption_key

        if not key:
            print(f"❌ No encryption key found in settings")
            print(f"   Current working directory: {os.getcwd()}")
            return None

        try:
            cipher = Fernet(key.encode())
        except Exception as e:
            print(f"❌ Invalid encryption key: {e}")
            return None

        prompts_file = Path('gmail/classification_prompts.enc')

        if not prompts_file.exists():
            print(f"❌ Prompts file not found: {prompts_file.absolute()}")
            return None

        try:
            encrypted = prompts_file.read_bytes()
            decrypted = cipher.decrypt(encrypted)
            return json.loads(decrypted)
        except Exception as e:
            print(f"❌ Error decrypting prompts: {e}")
            return None

    except Exception as e:
        print(f"❌ Error loading prompts: {e}")
        return None


def check_prompts(email_text, prompts_data):
    """
    Check which prompts match the email text.

    Each prompt can define a "min_match" field (default: 1).
    A prompt fires only if at least min_match of its keywords are found.

    Examples:
      min_match: 1  — any single keyword triggers it (current default)
      min_match: 2  — at least 2 keywords must appear
    """
    email_lower = email_text.lower()
    prompt_matches = {}

    for prompt in prompts_data.get('prompts', []):
        prompt_id   = prompt.get('id', 'unknown')
        prompt_name = prompt.get('name', 'Unknown')
        action      = prompt.get('action', 'mark_read')
        priority    = prompt.get('priority', 999)
        min_match   = prompt.get('min_match', 1)  # default: any one keyword

        matched_keywords = [
            kw for kw in prompt.get('patterns', [])
            if kw.lower() in email_lower
        ]

        if len(matched_keywords) >= min_match:
            prompt_matches[prompt_id] = {
                'prompt_id':    prompt_id,
                'prompt_name':  prompt_name,
                'action':       action,
                'priority':     priority,
                'min_match':    min_match,
                'matched':      len(matched_keywords),
                'keywords':     matched_keywords,
            }

    # Sort by priority (lower number = higher priority)
    return sorted(prompt_matches.values(), key=lambda x: x['priority'])


def display_results(matches, email_text):
    """Display match results in a readable format."""
    print("\n" + "=" * 80)
    print("📧 EMAIL PROMPT (KEYWORD) ANALYSIS")
    print("=" * 80)
    print("🔍 Matching method: Simple substring with min_match threshold")

    preview = email_text[:100].replace('\n', ' ')
    print(f"\n📝 Email preview: {preview}...")
    print(f"📏 Email length: {len(email_text)} characters")

    if not matches:
        print("\n❌ No prompts matched this email")
        print("   The email will NOT be marked as READ (default behavior)")
        return

    print(f"\n✅ Found {len(matches)} matching prompts:\n")

    for i, m in enumerate(matches, 1):
        print(f"{i}. {'─' * 70}")
        print(f"   Prompt:    {m['prompt_name']} (ID: {m['prompt_id']})")
        print(f"   Action:    {m['action']}")
        print(f"   Priority:  {m['priority']}")
        print(f"   min_match: {m['min_match']} (matched {m['matched']})")
        print(f"   Matching keywords ({m['matched']}):")
        for kw in m['keywords']:
            print(f"      • '{kw}'")

    best_match = matches[0]
    print("\n" + "=" * 80)
    print("🔴 RULE THAT WILL BE APPLIED (highest priority):")
    print("=" * 80)
    print(f"   Prompt:    {best_match['prompt_name']}")
    print(f"   Action:    {best_match['action']}")
    print(f"   Priority:  {best_match['priority']}")
    print(f"   min_match: {best_match['min_match']} (matched {best_match['matched']})")
    print(f"   Keywords matched: {', '.join(best_match['keywords'])}")

    if best_match['action'] == 'mark_read':
        print("   ⚠️  This email WILL BE MARKED AS READ")
    elif best_match['action'] == 'keep_unread':
        print("   ✅ This email WILL BE KEPT UNREAD")
    elif best_match['action'] == 'keep':
        print("   ✅ This email WILL BE KEPT UNREAD")
    elif best_match['action'] == 'process':
        print("   🔄 This email will be processed by the agent")
    else:
        print(f"   ❓ Unknown action: {best_match['action']}")

    if len(matches) > 1:
        print("\n" + "─" * 80)
        print("📋 Other matching prompts (in priority order):")
        for m in matches[1:]:
            print(f"   • {m['prompt_name']} — {', '.join(m['keywords'])} (priority {m['priority']}, min_match {m['min_match']})")


def main():
    parser = argparse.ArgumentParser(
        description='Test which PROMPT (keyword) matches an email',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Test with default email (city waste notification)
  python test_email_prompts.py

  # Test with custom email from file
  python test_email_prompts.py -f my_email.txt

  # Test with custom email text
  python test_email_prompts.py -t "Your email content here"

NOTE: Each prompt can define min_match (default 1).
      A prompt fires only if at least min_match keywords are found.
        """
    )

    parser.add_argument('-f', '--file', help='Path to file containing email text')
    parser.add_argument('-t', '--text', help='Email text to test (enclose in quotes)')

    args = parser.parse_args()

    if args.file:
        try:
            with open(args.file, 'r') as f:
                email_text = f.read()
            print(f"✅ Loaded email from: {args.file}")
        except Exception as e:
            print(f"❌ Error reading file: {e}")
            sys.exit(1)
    elif args.text:
        email_text = args.text
        print("✅ Using email text from command line")
    else:
        email_text = DEFAULT_EMAIL
        print("✅ Using default test email (city waste notification)")

    prompts_data = load_prompts()
    if not prompts_data:
        print("\n❌ Could not load prompts")
        sys.exit(1)

    print(f"\n📊 Loaded {len(prompts_data.get('prompts', []))} prompts")

    matches = check_prompts(email_text, prompts_data)
    display_results(matches, email_text)

    print("\n" + "=" * 80)


if __name__ == "__main__":
    main()
