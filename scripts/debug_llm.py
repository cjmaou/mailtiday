#!/usr/bin/env python3
import sys
sys.path.insert(0, '/home/john/myrepo/ai_agent')

from config.settings import get_settings
from utils.llm_utils import LLMClient
from agents.secure_bank_loader import get_bank_prompt
import pdfplumber

settings = get_settings()
llm_client = LLMClient(settings)

# Extract PDF text
pdf_path = '/home/john/myrepo/ai_agent/input/credit_cards/2026-05-14.pdf'
try:
    with pdfplumber.open(pdf_path) as pdf:
        content = ''
        for page in pdf.pages:
            text = page.extract_text()
            if text:
                content += text
    print(f"PDF loaded, {len(content)} chars")
except Exception as e:
    print(f"PDF error: {e}")
    sys.exit(1)

# Get prompt
prompt_template = get_bank_prompt('extraction')
content_preview = content[:5000]
prompt = prompt_template.format(filename='2026-05-14.pdf', content=content_preview)

print("Calling LLM...")
response = llm_client.generate(prompt)

print("=" * 60)
print("RAW RESPONSE:")
print("=" * 60)
print(response)
print("=" * 60)
