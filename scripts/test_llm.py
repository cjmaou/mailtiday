#!/usr/bin/env python3
"""Test LLM classification of trade confirmations."""

import sys
sys.path.insert(0, '/home/john/myrepo/ai_agent')

import requests
import json

# Direct test without using settings
OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL = "qwen2.5:1.5b"

print("=" * 60)
print("Testing LLM with trade confirmation email")
print(f"Ollama URL: {OLLAMA_URL}")
print(f"Model: {MODEL}")
print("=" * 60)
print()

# Test with a trade confirmation email
test_email = """From: alerts@nationalbank.ca
Subject: Trade Confirmation - META
Body: You bought 10 shares of META for $892.00 on June 8, 2026. Order executed."""

prompt = f"""Classify this email. Return ONLY valid JSON.

Email:
{test_email}

Rules:
- If this is a STOCK TRADE (bought/sold shares): category="trade_confirmation", action="read", amount=0, vendor=""
- If this is a BANK CHARGE (credit card purchase): category="bank_transaction", action="generate", amount=actual amount

Return JSON with: category, action, vendor, amount, date, card_last4

Example for stock trade: {{"category":"trade_confirmation","action":"read","vendor":"","amount":0,"date":"","card_last4":"0000"}}

Return ONLY JSON."""

print("Sending to Ollama...")
print()

try:
    response = requests.post(
        OLLAMA_URL,
        json={
            "model": MODEL,
            "prompt": prompt,
            "stream": False,
            "temperature": 0.1
        },
        timeout=30
    )
    
    if response.status_code == 200:
        result = response.json()
        print("LLM Response:")
        print(result.get("response", ""))
    else:
        print(f"Error: HTTP {response.status_code}")
        print(response.text)
        
except requests.exceptions.ConnectionError as e:
    print(f"Connection error: {e}")
    print("\nMake sure Ollama is running:")
    print("  ollama serve")
    print("\nCheck Ollama status:")
    print("  curl http://localhost:11434/api/tags")
except Exception as e:
    print(f"Error: {e}")

print()
print("=" * 60)
