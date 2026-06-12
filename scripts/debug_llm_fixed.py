import sys
sys.path.insert(0, '/home/john/myrepo/ai_agent')

from config.settings import get_settings
from utils.llm_utils import LLMClient
import pdfplumber
import json
import re

# Get prompt directly without using secure_bank_loader
settings = get_settings()
llm_client = LLMClient(settings)

# Extract PDF text
pdf_path = '/home/john/myrepo/ai_agent/input/credit_cards/2026-05-14.pdf'
with pdfplumber.open(pdf_path) as pdf:
    content = ''
    for page in pdf.pages:
        text = page.extract_text()
        if text:
            # Remove personal info
            text = re.sub(r'[A-Za-z]+\s+[A-Za-z]+\s+[A-Za-z]+', '[NAME REMOVED]', text)
            text = re.sub(r'\b\d{4,}\b', '[NUMBER REMOVED]', text)
            content += text

print(f"PDF loaded, {len(content)} chars")

# Simple prompt without complex formatting
prompt = f"""Extract credit card transactions from this PDF. Look for lines with dates and dollar amounts.

PDF content:
{content[:5000]}

Return ONLY a JSON object with a "transactions" array. Each transaction must have: date, merchant, amount.

Example: {{"transactions": [{{"date": "2026-04-15", "merchant": "STORE NAME", "amount": 27.54}}]}}

If no transactions, return {{"transactions": []}}"""

print("Calling LLM...")
response = llm_client.generate(prompt)

print("=" * 60)
print("LLM RESPONSE:")
print("=" * 60)
print(response[:1000])
print("=" * 60)

# Try to parse
try:
    clean = re.sub(r'```json|```', '', response).strip()
    data = json.loads(clean)
    print(f"\nSuccess! Found {len(data.get('transactions', []))} transactions")
except Exception as e:
    print(f"Parse error: {e}")
