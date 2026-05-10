import csv
from pathlib import Path
from datetime import datetime
from .base_module import BaseModule
from src.core.config import config
import re

class ExpenseTracker(BaseModule):
    def name(self) -> str:
        return "Expense Tracker"
    
    def _extract_from_text(self, text: str) -> dict:
        """Use LLM to extract expense data from text"""
        prompt = f"""Extract expense information from this receipt text. Return ONLY valid JSON.

Text: {text[:2000]}

Extract: vendor, total_amount, tax_amount, date (if present)

Example output: {{"vendor": "Starbucks", "total_amount": 5.45, "tax_amount": 0.45, "date": "2024-01-15"}}

JSON:"""
        
        response = self.llm.generate(prompt)
        return self.llm.extract_json(response)
    
    def _read_receipt_file(self, filepath: Path) -> str:
        """Read receipt file (text, PDF, image)"""
        if filepath.suffix.lower() == ".txt":
            with open(filepath, "r", encoding="utf-8") as f:
                return f.read()
        elif filepath.suffix.lower() == ".pdf":
            try:
                import pdfplumber
                with pdfplumber.open(filepath) as pdf:
                    return " ".join(page.extract_text() for page in pdf.pages)
            except ImportError:
                return ""
        elif filepath.suffix.lower() in [".png", ".jpg", ".jpeg"]:
            try:
                import pytesseract
                from PIL import Image
                image = Image.open(filepath)
                return pytesseract.image_to_string(image)
            except ImportError:
                return ""
        return ""
    
    def _save_to_csv(self, expense_data: dict, filepath: Path):
        """Save expense to CSV"""
        file_exists = filepath.exists()
        
        with open(filepath, "a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            if not file_exists:
                writer.writerow(["Date", "Vendor", "Total", "Tax", "Source File", "Timestamp"])
            
            writer.writerow([
                expense_data.get("date", datetime.now().strftime("%Y-%m-%d")),
                expense_data.get("vendor", "Unknown"),
                expense_data.get("total_amount", 0),
                expense_data.get("tax_amount", 0),
                expense_data.get("source_file", ""),
                datetime.now().isoformat()
            ])
    
    def process(self) -> dict:
        """Process all new receipts in folder"""
        processed = []
        errors = []
        
        for filepath in config.receipts_folder.glob("*"):
            if filepath.is_file():
                text = self._read_receipt_file(filepath)
                if text:
                    extracted = self._extract_from_text(text)
                    if extracted:
                        extracted["source_file"] = filepath.name
                        self._save_to_csv(extracted, config.expenses_csv)
                        processed.append(filepath.name)
                        
                        # Optionally move processed file
                        # filepath.rename(config.receipts_folder / "processed" / filepath.name)
                    else:
                        errors.append(f"Could not extract: {filepath.name}")
                else:
                    errors.append(f"Could not read: {filepath.name}")
        
        return {
            "success": True,
            "processed": processed,
            "errors": errors,
            "csv_path": str(config.expenses_csv)
        }

