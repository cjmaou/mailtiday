#!/usr/bin/env python3
"""Test LLM using the actual prompts.enc file."""

import sys
sys.path.insert(0, '/home/john/myrepo/ai_agent')

import requests
import json
from pathlib import Path
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
import base64
import hashlib
import platform
import uuid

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

def get_cipher():
    machine_id = get_machine_id()
    salt = b'ai_agent_permanent_salt_v2'
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=100000,
    )
    key = base64.urlsafe_b64encode(kdf.derive(machine_id.encode()))
    return Fernet(key)

# Load the actual prompts from prompts.enc
gmail_dir = Path("/home/john/myrepo/ai_agent/agents/gmail")
prompts_file = gmail_dir / "prompts.enc"

cipher = get_cipher()
encrypted = prompts_file.read_bytes()
decrypted = cipher.decrypt(encrypted)
prompts = json.loads(decrypted)

classification_prompt = prompts.get("classification", "")

print("=" * 60)
print("Testing LLM with ACTUAL prompts.enc")
print("=" * 60)
print(f"Prompt length: {len(classification_prompt)} characters")
print()

# Test email
test_email = {
    'sender': 'alerts@nationalbank.ca',
    'subject': 'Trade Confirmation - META',
    'body': 'You bought 10 shares of META for $892.00 on June 8, 2026. Order executed.'
}

# Build the full prompt
full_prompt = classification_prompt.format(
    sender=test_email['sender'],
    subject=test_email['subject'],
    body=test_email['body']
)

print("Sending to Ollama...")
print()

try:
    response = requests.post(
        "http://localhost:11434/api/generate",
        json={
            "model": "qwen2.5:1.5b",
            "prompt": full_prompt,
            "stream": False,
            "temperature": 0.1
        },
        timeout=60
    )
    
    if response.status_code == 200:
        result = response.json()
        print("LLM Response:")
        print(result.get("response", ""))
    else:
        print(f"Error: HTTP {response.status_code}")
        
except Exception as e:
    print(f"Error: {e}")
