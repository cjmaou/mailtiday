# view_prompts.py
import json
import base64
import hashlib
import platform
import uuid
from pathlib import Path
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

def get_machine_id():
    identifiers = [
        platform.node(),
        str(uuid.getnode()),
        platform.machine(),
    ]
    try:
        with open('/etc/machine-id', 'r') as f:
            identifiers.append(f.read().strip())
    except:
        pass
    combined = '|'.join(identifiers)
    return hashlib.sha256(combined.encode()).hexdigest()[:32]

def decrypt_file(filepath):
    machine_id = get_machine_id()
    salt = b'ai_agent_permanent_salt_v2'
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=100000,
    )
    key = base64.urlsafe_b64encode(kdf.derive(machine_id.encode()))
    cipher = Fernet(key)
    
    encrypted = Path(filepath).read_bytes()
    decrypted = cipher.decrypt(encrypted)
    return json.loads(decrypted)

# View current prompts
prompts_file = Path("/home/john/myrepo/ai_agent/agents/gmail/prompts.enc")
data = decrypt_file(prompts_file)

print("=" * 60)
print("Current classification prompt:")
print("=" * 60)
print(data.get("classification", ""))
print("\n" + "=" * 60)
print("Current extraction prompt:")
print("=" * 60)
print(data.get("extraction_retry", ""))