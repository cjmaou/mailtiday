cat > /home/john/myrepo/ai_agent/scripts/view_enc_content.py << 'EOF'
#!/usr/bin/env python3
# ============================================================
# Script: view_enc_content.py
# Purpose: Select and view decrypted content of .enc files
# ============================================================

import sys
print("\n" + "=" * 60)
with open(__file__) as f:
    print(''.join(f.readlines()[:5]), end='')
print("=" * 60 + "\n")

import sys
sys.path.insert(0, '/home/john/myrepo/ai_agent')

from pathlib import Path
from config.settings import get_settings
from cryptography.fernet import Fernet
import json

settings = get_settings()
key = settings.encryption_key

if not key:
    print("❌ ENCRYPTION_KEY not found in settings")
    sys.exit(1)

cipher = Fernet(key.encode())

# Find all .enc files
enc_files = []
for pattern in ['**/*.enc', '**/*.enc']:
    enc_files.extend(Path('/home/john/myrepo/ai_agent/agents').glob(pattern))
    enc_files.extend(Path('/home/john/myrepo/ai_agent/agents/gmail').glob(pattern))
    enc_files.extend(Path('/home/john/.ai_agent/tokens').glob('*.enc'))

# Remove duplicates
enc_files = list(set(enc_files))

print("📁 AVAILABLE .ENC FILES\n" + "-" * 40)
for i, f in enumerate(enc_files):
    rel_path = f.relative_to('/home/john/myrepo/ai_agent') if '/home/john/myrepo/ai_agent' in str(f) else f
    size = f.stat().st_size
    print(f"{i+1:2}. {rel_path} ({size} bytes)")

print("\n" + "-" * 40)
choice = input(f"Enter file number (1-{len(enc_files)}) or 'q' to quit: ").strip()

if choice.lower() == 'q':
    sys.exit(0)

try:
    idx = int(choice) - 1
    if idx < 0 or idx >= len(enc_files):
        print("❌ Invalid selection")
        sys.exit(1)
    
    enc_file = enc_files[idx]
    print(f"\n📄 Decrypting: {enc_file.name}\n" + "=" * 60)
    
    encrypted = enc_file.read_bytes()
    decrypted = cipher.decrypt(encrypted)
    
    # Try to parse as JSON
    try:
        data = json.loads(decrypted)
        print(json.dumps(data, indent=2, default=str))
    except json.JSONDecodeError:
        # Not JSON, show as text
        print(decrypted.decode('utf-8', errors='ignore'))
    
    print("\n" + "=" * 60)
    
    # Ask if user wants to save to file
    save = input("Save to file? (y/n): ").strip().lower()
    if save == 'y':
        output_file = Path(f"/tmp/{enc_file.stem}_decrypted.txt")
        with open(output_file, 'w') as f:
            try:
                json.dump(data, f, indent=2, default=str)
            except:
                f.write(decrypted.decode('utf-8', errors='ignore'))
        print(f"✅ Saved to {output_file}")
    
except Exception as e:
    print(f"❌ Error: {e}")
EOF

chmod +x /home/john/myrepo/ai_agent/scripts/view_enc_content.py

python3 /home/john/myrepo/ai_agent/scripts/view_enc_content.py