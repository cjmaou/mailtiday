# Try to extract text from the PDF manually
cd /home/john/myrepo/ai_agent && python -c "
import pdfplumber
pdf_path = 'input/credit_cards/2026-05-14.pdf'
try:
    with pdfplumber.open(pdf_path) as pdf:
        text = ''
        for page in pdf.pages:
            page_text = page.extract_text()
            if page_text:
                text += page_text
        print('PDF text length:', len(text))
        print('First 1000 chars:')
        print(text[:1000])
except Exception as e:
    print(f'Error: {e}')
"