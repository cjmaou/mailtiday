#!/usr/bin/env python3
# ============================================================
# Script: fix_gmail_auth.py
# Purpose: Fix Gmail agent credentials validation
# ============================================================

import sys
print("\n" + "=" * 60)
with open(__file__) as f:
    print(''.join(f.readlines()[:5]), end='')
print("=" * 60 + "\n")

sys.path.insert(0, '/home/john/myrepo/ai_agent')

from pathlib import Path

# Update gmail_account_manager.py
manager_file = Path('/home/john/myrepo/ai_agent/agents/gmail_account_manager.py')
content = manager_file.read_text()

# Add validation method if not exists
if '_validate_credentials' not in content:
    validation_method = '''
    def _validate_credentials(self, config):
        """Check if credentials file exists and log error if missing"""
        creds_path = Path(config.credentials).expanduser()
        if not creds_path.exists():
            logger.error(f"❌ MISSING CREDENTIALS for account '{config.account_name}'")
            logger.error(f"   Expected: {creds_path}")
            logger.error(f"   Please download OAuth client secret JSON from Google Cloud Console")
            raise FileNotFoundError(f"Credentials file not found: {creds_path}")
        return True
'''
    content = content.replace('class GmailAccountManager:', 'class GmailAccountManager:\n' + validation_method)
    manager_file.write_text(content)
    print("✅ Added validation method")

# Update __init__ to call validation
content = manager_file.read_text()
if 'self._validate_credentials' not in content:
    content = content.replace(
        'self._account_configs = self._load_account_configs()',
        'self._account_configs = self._load_account_configs()\n        for config in self._account_configs:\n            if config.enabled:\n                self._validate_credentials(config)'
    )
    manager_file.write_text(content)
    print("✅ Added validation call in __init__")

print("Done!")
