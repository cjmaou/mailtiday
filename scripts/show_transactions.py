#!/usr/bin/env python3
# ============================================================
# Script: show_transactions.py
# Purpose: Display transaction lines from PDF for debugging
# ============================================================

import sys
sys.path.insert(0, '/home/john/myrepo/ai_agent')

import pdfplumber
import re

pdf_path = '/home/john/myrepo/ai_agent/input/credit_cards/2026-05-14.pdf'

print("=" * 60)
print("PDF Transaction Lines")
print("=" * 60)

with pdfplumber.open(pdf_path) as pdf:
    for page_num, page in enumerate(pdf.pages):
        text = page.extract_text()
        if text:
            print(f"\n--- PAGE {page_num + 1} ---")
            lines = text.split('\n')
            for i, line in enumerate(lines):
                # Look for lines with dollar amounts
                if '$' in line:
                    # Remove personal info
                    clean_line = re.sub(r'[A-Za-z]+\s+[A-Za-z]+\s+[A-Za-z]+', '[NAME]', line)
                    clean_line = re.sub(r'\b\d{4,}\b', '[NUM]', clean_line)
                    clean_line = re.sub(r'[A-Z][a-z]+ [A-Z][a-z]+', '[NAME]', clean_line)
                    print(f"  {i:3}: {clean_line[:120]}")
