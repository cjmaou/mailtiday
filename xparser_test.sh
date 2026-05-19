

python -c "
import pdfplumber
import re

pdf_path = 'input/credit_cards/capitalone-2026-05.pdf'

with pdfplumber.open(pdf_path) as pdf:
    for page_num, page in enumerate(pdf.pages):
        text = page.extract_text()
        if text:
            print(f'\n=== PAGE {page_num + 1} ===')
            # Find where transactions are
            if 'Transactions' in text:
                # Find the line number where 'Transactions' appears
                lines = text.split('\n')
                for i, line in enumerate(lines):
                    if 'Transactions' in line or 'TransDate' in line or 'PostDate' in line:
                        print(f'Line {i}: {line[:100]}')
                        # Print next 20 lines
                        for j in range(i+1, min(i+20, len(lines))):
                            if lines[j].strip():
                                print(f'  {j}: {lines[j][:100]}')
                        print('---')
"