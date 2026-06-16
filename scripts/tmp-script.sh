cat > /home/john/myrepo/ai_agent/scripts/show_patterns.py << 'EOF'
#!/usr/bin/env python3
# ============================================================
# Script: show_patterns.py
# Purpose: Display all cached patterns (classification, bank, structured)
# ============================================================

import sys
sys.path.insert(0, '/home/john/myrepo/ai_agent')

from pathlib import Path
import json
from cryptography.fernet import Fernet
from config.settings import get_settings

def main():
    settings = get_settings()
    key = settings.encryption_key
    cipher = Fernet(key.encode())
    
    # 1. Classification Patterns (Trade Confirmation Detection)
    print('=' * 60)
    print('CLASSIFICATION PATTERNS (Trade Confirmation Detection)')
    print('=' * 60)
    
    patterns_file = Path('agents/classification_patterns.enc')
    if patterns_file.exists():
        encrypted = patterns_file.read_bytes()
        decrypted = cipher.decrypt(encrypted)
        data = json.loads(decrypted)
        
        for cat, patterns in data.items():
            print(f'\nCategory: {cat}')
            print(f'  Action: {patterns.get("action", "read")}')
            print(f'  Patterns:')
            for p in patterns.get('patterns', []):
                print(f'    - {p}')
            print(f'  Phrases:')
            for p in patterns.get('phrases', []):
                print(f'    - {p}')
    else:
        print('No classification patterns file')
    
    # 2. Bank Patterns (Credit Card Statement Parsing)
    print('\n' + '=' * 60)
    print('BANK PATTERNS (Credit Card Statement Parsing)')
    print('=' * 60)
    
    bank_file = Path('agents/credit_card_patterns.enc')
    if bank_file.exists():
        encrypted = bank_file.read_bytes()
        decrypted = cipher.decrypt(encrypted)
        data = json.loads(decrypted)
        
        for bank, patterns in data.items():
            print(f'\nBank: {bank.upper()}')
            print(f'  Currency: {patterns.get("currency", "CAD")}')
            print(f'  Patterns:')
            for p in patterns.get('patterns', []):
                print(f'    - {p[:80]}...')
    else:
        print('No bank patterns file')
    
    # 3. Structured Patterns (Self-Learned from LLM)
    print('\n' + '=' * 60)
    print('STRUCTURED PATTERNS (Self-Learned from LLM)')
    print('=' * 60)
    
    cache_file = Path('gmail/structured_patterns.enc')
    if cache_file.exists():
        try:
            encrypted = cache_file.read_bytes()
            decrypted = cipher.decrypt(encrypted)
            data = json.loads(decrypted)
            patterns = data.get('patterns', [])
            
            if patterns:
                print(f'Total learned patterns: {len(patterns)}')
                for i, p in enumerate(patterns[:5]):
                    print(f'\nPattern {i+1}:')
                    print(f'  Pattern ID: {p.get("pattern_id", "unknown")}')
                    print(f'  Bank: {p.get("bank_name", "unknown")}')
                    print(f'  Indicators: {p.get("indicators", [])}')
                    print(f'  Uses: {p.get("uses", 0)}')
                    print(f'  Confidence: {p.get("confidence", 0)}')
                if len(patterns) > 5:
                    print(f'\n... and {len(patterns) - 5} more patterns')
            else:
                print('No learned patterns yet - will populate as LLM succeeds')
        except Exception as e:
            print(f'Could not decrypt structured patterns: {e}')
    else:
        print('No structured patterns file yet - will be created on first LLM success')
    
    print('\n' + '=' * 60)
    print('SUMMARY: Agent can work without LLM using these patterns!')
    print('=' * 60)

if __name__ == "__main__":
    main()
EOF

chmod +x /home/john/myrepo/ai_agent/scripts/show_patterns.py

echo "✅ Script saved to: /home/john/myrepo/ai_agent/scripts/show_patterns.py"
echo ""
echo "Run it with: python scripts/show_patterns.py"