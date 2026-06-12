# ai_agent/agents/credit_card_agent.py - With data cleaning

import csv
import logging
import shutil
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any

from .credit_card_models import Transaction
from .credit_card_base_parser import BaseParser
from .credit_card_chain import create_credit_card_chain
from .credit_card_utils import categorize_transaction
from .credit_card_snapshot import SnapshotDeduplicator
from .credit_card_summary import CreditCardSummary

logger = logging.getLogger(__name__)

# Try to import PDF libraries
try:
    import pdfplumber
    PDFPLUMBER_AVAILABLE = True
except ImportError:
    PDFPLUMBER_AVAILABLE = False
    logger.warning("pdfplumber not installed. Install with: pip install pdfplumber")


class CreditCardAgent:
    
    def __init__(self, settings, llm_client):
        self.settings = settings
        self.llm_client = llm_client
        self.input_dir = Path(settings.input_credit_cards_dir)
        self.output_dir = Path(settings.output_credits_dir)
        self.processed_dir = self.input_dir / 'processed'
        self.failed_dir = self.input_dir / 'failed'
        self.auto_categorize = getattr(settings, 'credit_cards_auto_categorize', True)
        self.chain = create_credit_card_chain(self.llm_client)

        for d in (self.input_dir, self.output_dir, self.processed_dir, self.failed_dir):
            d.mkdir(parents=True, exist_ok=True)

        from utils.billing_period import BillingPeriodHandler
        self.billing = BillingPeriodHandler()
        
        # Initialize parsers
        
        # Initialize snapshot deduplicator
        tracking_file = self.output_dir / "processed_statements_snapshot.json"
        self.deduplicator = SnapshotDeduplicator(tracking_file, sample_size=3, match_threshold=0.7)

        logger.info(f"CreditCardAgent ready — input: {self.input_dir}")

    # =========================================================
    # DATA CLEANING FUNCTIONS
    # =========================================================

    def _remove_all_special_chars(self, text: str) -> str:
        """Remove ALL special characters, symbols, emojis, and non-ASCII chars"""
        if not text:
            return ""
        
        # Normalize Unicode (separates ®, ™, © from characters)
        text = unicodedata.normalize('NFKD', text)
        
        # Remove all non-ASCII characters
        text = text.encode('ASCII', 'ignore').decode('ASCII')
        
        # Remove remaining non-printable characters
        text = ''.join(char for char in text if char.isprintable())
        
        # Replace problematic characters
        replacements = {
            '#': ' ',
            '@': ' at ',
            '&': ' and ',
            '|': ' ',
            '\\': ' ',
            '/': ' ',
            '*': '',
            '_': ' ',
            '[': ' ',
            ']': ' ',
            '(': ' ',
            ')': ' ',
            '{': ' ',
            '}': ' ',
            '<': ' ',
            '>': ' ',
            ';': ' ',
            ':': ' ',
            '!': ' ',
            '?': ' ',
            '=': ' ',
            '+': ' ',
            '~': ' ',
            '`': ' ',
            '"': ' ',
            "'": ' ',
            ',': ' ',
            '®': '',
            '™': '',
            '©': '',
            '°': ' ',
            '€': 'EUR ',
            '£': 'GBP ',
            '¥': 'JPY ',
            '★': '',
            '♥': '',
            '☆': '',
            '✓': '',
            '✔': '',
        }
        
        for old, new in replacements.items():
            text = text.replace(old, new)
        
        # Remove multiple spaces
        text = re.sub(r'\s+', ' ', text)
        
        return text.strip()

    def _clean_merchant_name(self, merchant: str) -> str:
        """Clean merchant name - removes store numbers, locations, special chars"""
        if not merchant:
            return "Unknown"
        
        merchant_str = str(merchant)
        
        # Remove ALL special characters first
        merchant_str = self._remove_all_special_chars(merchant_str)
        
        # Remove patterns (store numbers, locations)
        patterns_to_remove = [
            r'\b\d{3,}\b',           # Any number with 3+ digits
            r'\b[A-Z]{2}\b',         # Two-letter codes (AB, BC, ON, QC)
            r'\b(?:STORE|INC|LLC|LTD|CORP|CO)\b',
            r'\b(?:CALGARY|EDMONTON|VANCOUVER|TORONTO|OTTAWA|MONTREAL|WINNIPEG)\b',
            r'\b(?:ALBERTA|BRITISH|COLUMBIA|ONTARIO|QUEBEC)\b',
            r'[#\d]+',
            r'\s+#\s*\d+',
            r'\,\s*NO$',
            r'\s+NO$',
        ]
        
        for pattern in patterns_to_remove:
            merchant_str = re.sub(pattern, '', merchant_str, flags=re.IGNORECASE)
        
        # Clean multiple spaces
        merchant_str = re.sub(r'\s+', ' ', merchant_str)
        merchant_str = merchant_str.strip()
        
        # Remove leading/trailing non-letters
        merchant_str = re.sub(r'^[^A-Za-z]+', '', merchant_str)
        merchant_str = re.sub(r'[^A-Za-z]+$', '', merchant_str)
        
        if not merchant_str or len(merchant_str) < 2:
            return "Unknown"
        
        # Normalize common merchant names
        merchant_upper = merchant_str.upper()
        merchant_map = {
            'TIM HORTONS': 'Tim Hortons',
            'TIMHORTONS': 'Tim Hortons',
            'STARBUCKS': 'Starbucks',
            'WALMART': 'Walmart',
            'COSTCO': 'Costco',
            'TARGET': 'Target',
            'SAFEWAY': 'Safeway',
            'LOBLAWS': 'Loblaws',
            'SOBEYS': 'Sobeys',
            'MCDONALDS': "McDonald's",
            'TOPS': 'Tops Supermarket',
            'T AND T': 'T&T Supermarket',
            'T&T': 'T&T Supermarket',
            'RBC': 'RBC',
            'ROYAL BANK': 'RBC',
            'CAPITAL ONE': 'Capital One',
            'AMEX': 'American Express',
        }
        
        for key, value in merchant_map.items():
            if key in merchant_upper:
                return value
        
        # Capitalize properly
        return merchant_str.title()

    def _clean_bank_name(self, bank: str) -> str:
        """Clean bank name"""
        if not bank:
            return "Unknown"
        
        bank = self._remove_all_special_chars(bank)
        bank_map = {
            'RBC': 'RBC',
            'ROYAL BANK': 'RBC',
            'CAPITAL ONE': 'Capital One',
            'AMEX': 'American Express',
            'AMERICAN EXPRESS': 'American Express',
            'ROGERS': 'Rogers Bank',
        }
        
        for key, value in bank_map.items():
            if key.upper() in bank.upper():
                return value
        
        return bank.title() if bank else "Unknown"

    def _clean_category(self, category: str) -> str:
        """Clean and validate category"""
        if not category:
            return "other"
        
        category = self._remove_all_special_chars(category).lower()
        
        valid_categories = [
            'food', 'dining', 'grocery', 'transport', 'shopping',
            'entertainment', 'utilities', 'health', 'other'
        ]
        
        category_map = {
            'dining': 'dining',
            'restaurant': 'dining',
            'food': 'food',
            'groceries': 'grocery',
            'grocery': 'grocery',
            'transport': 'transport',
            'uber': 'transport',
            'taxi': 'transport',
            'shopping': 'shopping',
            'retail': 'shopping',
        }
        
        for key, value in category_map.items():
            if key in category:
                return value
        
        return category if category in valid_categories else "other"

    # =========================================================
    # PDF EXTRACTION
    # =========================================================

    def _extract_pdf_text(self, pdf_path: Path) -> str:
        """Extract and clean text from PDF"""
        if not PDFPLUMBER_AVAILABLE:
            return ""
        
        try:
            with pdfplumber.open(pdf_path) as pdf:
                text = ""
                for page in pdf.pages:
                    page_text = page.extract_text()
                    if page_text:
                        # Clean while extracting
                        page_text = self._remove_all_special_chars(page_text)
                        text += page_text + "\n"
                return text
        except Exception as e:
            logger.error(f"PDF extraction failed for {pdf_path.name}: {e}")
            return ""

    def _parse_statement(self, pdf_path: Path) -> List[Transaction]:
        """Parse PDF using chain of responsibility (self-learning)"""
        content = self._extract_pdf_text(pdf_path)
        raw_content = self._extract_pdf_text_raw(pdf_path)
        
        if not content and not raw_content:
            logger.warning(f"No text extracted from {pdf_path.name}")
            return []
        
        # Use raw content for LLM (preserves merchant names)
        llm_content = raw_content if raw_content else content
        
        results = self.chain.process_pdf(llm_content, pdf_path.name)
        
        if not results:
            logger.warning(f"No transactions extracted from {pdf_path.name}")
            return []
        
        # Convert TransactionResult to Transaction objects
        transactions = []
        for result in results:
            if result.success and result.amount > 0:
                tx = Transaction(
                    date=result.date,
                    bank=result.bank if hasattr(result, 'bank') else self._detect_bank(content, pdf_path.name),
                    merchant=self._clean_merchant_name(result.merchant),
                    category='other',
                    amount=result.amount,
                    currency=result.currency,
                    original_description=self._remove_all_special_chars(result.original_description),
                    is_credit=result.is_credit,
                )
                
                if self.auto_categorize:
                    tx.category = self._clean_category(categorize_transaction(tx.merchant, tx.original_description))
                
                transactions.append(tx)
        
        logger.info(f"Extracted {len(transactions)} transactions from {pdf_path.name}")
        return transactions
    def _save_transactions(self, transactions: List[Transaction], year: int, month: int):
        """Save transactions to CSV with full cleaning"""
        out = self.output_dir / f"credit_details_{year}_{month:02d}.csv"
        new = not out.exists()
        fields = ['date', 'bank', 'merchant', 'category', 'amount', 'currency', 'original_description', 'is_credit']
        
        with open(out, 'a', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            if new:
                writer.writeheader()
            
            for tx in transactions:
                # Clean all fields before writing
                writer.writerow({
                    'date': tx.date[:10] if tx.date else datetime.now().strftime("%Y-%m-%d"),
                    'bank': self._clean_bank_name(tx.bank),
                    'merchant': self._clean_merchant_name(tx.merchant),
                    'category': self._clean_category(tx.category),
                    'amount': f"{tx.amount:.2f}",
                    'currency': tx.currency.upper() if tx.currency else 'CAD',
                    'original_description': self._remove_all_special_chars(tx.original_description)[:100],
                    'is_credit': 'Yes' if tx.is_credit else 'No',
                })
        
        logger.info(f"Saved {len(transactions)} cleaned transactions → {out.name}")

    # =========================================================
    # CLEAN EXISTING CSV
    # =========================================================

    def clean_existing_csv(self, year: int = None, month: int = None):
        """Clean existing CSV files (remove special chars)"""
        if year and month:
            csv_files = [self.output_dir / f"credit_details_{year}_{month:02d}.csv"]
        else:
            csv_files = list(self.output_dir.glob("credit_details_*.csv"))
        
        cleaned_count = 0
        for csv_path in csv_files:
            if not csv_path.exists():
                continue
            
            # Read all rows
            rows = []
            with open(csv_path, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                fieldnames = reader.fieldnames
                for row in reader:
                    # Clean merchant name
                    original = row.get('merchant', '')
                    cleaned = self._clean_merchant_name(original)
                    if cleaned != original:
                        logger.info(f"Cleaning: '{original}' -> '{cleaned}'")
                        row['merchant'] = cleaned
                    
                    # Clean other fields
                    row['bank'] = self._clean_bank_name(row.get('bank', ''))
                    row['category'] = self._clean_category(row.get('category', ''))
                    row['original_description'] = self._remove_all_special_chars(row.get('original_description', ''))[:100]
                    
                    rows.append(row)
            
            # Write back cleaned data
            with open(csv_path, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(rows)
            
            cleaned_count += len(rows)
            logger.info(f"Cleaned {len(rows)} rows in {csv_path.name}")
        
        return {"status": "success", "cleaned": cleaned_count}

    # =========================================================
    # MAIN PROCESSING
    # =========================================================

    def process_statements(self, target_year: int = None, target_month: int = None) -> Dict[str, Any]:
        """Process all PDF statements in input folder"""
        logger.info("=" * 50)
        logger.info("PROCESSING CREDIT CARD STATEMENTS")
        logger.info("=" * 50)

        pdf_files = list(self.input_dir.glob('*.pdf'))
        if not pdf_files:
            return {"status": "no_files", "message": "No PDF statements found in input/credit_cards/"}

        logger.info(f"Found {len(pdf_files)} statement(s) to process")

        year = target_year or datetime.now().year
        month = target_month or datetime.now().month
        
        all_transactions = []
        duplicate_files = []
        failed_files = []

        for pdf_file in pdf_files:
            try:
                transactions = self._parse_statement(pdf_file)
                
                if not transactions:
                    self._move(pdf_file, success=False)
                    failed_files.append({"file": pdf_file.name, "error": "No transactions found"})
                    continue
                
                # Check for duplicates using snapshot
                is_duplicate, dedup_report = self.deduplicator.is_duplicate(transactions, pdf_file.name)
                
                if is_duplicate:
                    duplicate_files.append({"file": pdf_file.name, "reason": dedup_report.get('reason', 'Duplicate')})
                    self._move(pdf_file, success=True)
                    continue
                
                # Save cleaned transactions
                self._save_transactions(transactions, year, month)
                all_transactions.extend(transactions)
                
                # Mark as processed
                bank = self.billing.detect_bank(pdf_file)
                self.deduplicator.mark_processed(transactions, pdf_file.name, bank)
                self._move(pdf_file, success=True)
                
                logger.info(f"  ✅ {pdf_file.name} → {len(transactions)} transactions saved")
                
            except Exception as e:
                logger.error(f"  ❌ {pdf_file.name}: {e}")
                failed_files.append({"file": pdf_file.name, "error": str(e)})
                self._move(pdf_file, success=False)

        total_cad = sum(t.amount for t in all_transactions if not t.is_credit and t.currency == 'CAD')
        total_usd = sum(t.amount for t in all_transactions if not t.is_credit and t.currency == 'USD')

        return {
            "status": "success",
            "new_transactions": len(all_transactions),
            "duplicate_statements": len(duplicate_files),
            "duplicate_files": duplicate_files,
            "failed_files": failed_files,
            "total_spent_cad": round(total_cad, 2),
            "total_spent_usd": round(total_usd, 2),
            "output_file": f"credit_details_{year}_{month:02d}.csv",
            "message": f"Added {len(all_transactions)} new transactions, skipped {len(duplicate_files)} duplicates"
        }

    def _move(self, pdf_path: Path, success: bool):
        """Move PDF to processed or failed folder"""
        dest = (self.processed_dir if success else self.failed_dir) / pdf_path.name
        try:
            shutil.move(str(pdf_path), str(dest))
            logger.info(f"Moved {pdf_path.name} to {dest.parent.name}/")
        except Exception as e:
            logger.error(f"Could not move {pdf_path.name}: {e}")

    def reset_deduplicator(self):
        """Reset the deduplicator"""
        self.deduplicator.clear()
        logger.info("Deduplicator reset")

    def get_transactions(self, year: int = None, month: int = None) -> Dict[str, Any]:
        """Get transactions for a specific month"""
        now = datetime.now()
        year = year or now.year
        month = month or now.month
        path = self.output_dir / f"credit_details_{year}_{month:02d}.csv"
        
        if not path.exists():
            return {"status": "no_data", "message": f"No data for {year}-{month:02d}"}
        
        try:
            transactions = []
            with open(path, encoding='utf-8') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    transactions.append(row)
            return {"status": "success", "year": year, "month": month, "total_transactions": len(transactions), "transactions": transactions}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    def get_summary_up_to_date(self, year: int = None, month: int = None) -> Dict[str, Any]:
        """Get summary of all credit card transactions"""
        usd_rate = getattr(self.settings, 'credit_cards_usd_to_cad_rate', 1.35)
        summary_generator = CreditCardSummary(self.output_dir, usd_to_cad_rate=usd_rate)
        return summary_generator.get_summary_up_to_date(year=year, month=month)

    def export_summary(self, year: int = None, month: int = None) -> Path:
        """Export summary to JSON file"""
        usd_rate = getattr(self.settings, 'credit_cards_usd_to_cad_rate', 1.35)
        summary_generator = CreditCardSummary(self.output_dir, usd_to_cad_rate=usd_rate)
        summary = summary_generator.get_summary_up_to_date(year=year, month=month)
        if summary.get('status') == 'success':
            return summary_generator.export_summary(summary)
        return None



    def _extract_pdf_text_raw(self, pdf_path: Path) -> str:
        """Extract raw text from PDF (no cleaning) for LLM parsing"""
        if not PDFPLUMBER_AVAILABLE:
            return ""
        
        try:
            with pdfplumber.open(pdf_path) as pdf:
                text = ""
                for page in pdf.pages:
                    page_text = page.extract_text()
                    if page_text:
                        # NO cleaning - keep raw for LLM
                        text += page_text + "\n"
                return text
        except Exception as e:
            logger.error(f"PDF extraction failed for {pdf_path.name}: {e}")
            return ""


__all__ = ['CreditCardAgent']