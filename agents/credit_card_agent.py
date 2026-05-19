# ai_agent/agents/credit_card_agent.py - With snapshot deduplication

import csv
import logging
import shutil
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any

from .credit_card_models import Transaction
from .credit_card_base_parser import BaseParser
from .credit_card_rbc_parser import RBCParser
from .credit_card_capitalone_parser import CapitalOneParser
from .credit_card_amex_parser import AmexParser
from .credit_card_rogers_parser import RogersParser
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
        self.output_dir = Path(settings.output_expenses_dir)
        self.processed_dir = self.input_dir / 'processed'
        self.failed_dir = self.input_dir / 'failed'
        self.auto_categorize = getattr(settings, 'credit_cards_auto_categorize', True)

        for d in (self.input_dir, self.output_dir, self.processed_dir, self.failed_dir):
            d.mkdir(parents=True, exist_ok=True)

        from utils.billing_period import BillingPeriodHandler
        self.billing = BillingPeriodHandler()
        
        # Initialize parsers
        self.parsers = {
            'rbc': RBCParser(),
            'capital_one': CapitalOneParser(),
            'capitalone': CapitalOneParser(),
            'amex': AmexParser(),
            'rogers': RogersParser(),
        }
        
        # Initialize snapshot deduplicator (uses separate tracking file, not CSV)
        tracking_file = self.output_dir / "processed_statements_snapshot.json"
        self.deduplicator = SnapshotDeduplicator(tracking_file, sample_size=3, match_threshold=0.7)

        logger.info(f"CreditCardAgent ready — input: {self.input_dir}")

    def _extract_pdf_text(self, pdf_path: Path) -> str:
        """Extract text from PDF using pdfplumber"""
        if not PDFPLUMBER_AVAILABLE:
            return ""
        
        try:
            with pdfplumber.open(pdf_path) as pdf:
                text = ""
                for page in pdf.pages:
                    page_text = page.extract_text()
                    if page_text:
                        text += page_text + "\n"
                return text
        except Exception as e:
            logger.error(f"PDF extraction failed for {pdf_path.name}: {e}")
            return ""

    def _parse_statement(self, pdf_path: Path) -> List[Transaction]:
        """Parse PDF using appropriate bank parser"""
        bank = self.billing.detect_bank(pdf_path)
        content = self._extract_pdf_text(pdf_path)
        
        if not content:
            logger.warning(f"No text extracted from {pdf_path.name}")
            return []
        
        # Try to detect bank from content if filename detection failed
        if bank == 'unknown':
            if 'Capital One' in content or 'capitalone' in content.lower():
                bank = 'capital_one'
                logger.info(f"Detected Capital One from content for {pdf_path.name}")
            elif 'RBC' in content or 'royal bank' in content.lower():
                bank = 'rbc'
                logger.info(f"Detected RBC from content for {pdf_path.name}")
        
        parser = self.parsers.get(bank)
        if parser:
            transactions = parser.parse(content, pdf_path.name)
            logger.info(f"{parser.get_bank_name()}: parsed {len(transactions)} transactions")
            return transactions
        else:
            logger.warning(f"No parser found for bank: {bank} (file: {pdf_path.name})")
            return []

    def process_statements(self, target_year: int = None, target_month: int = None) -> Dict[str, Any]:
        """
        Process all PDF statements in input folder.
        Uses snapshot-based duplicate detection to avoid reprocessing.
        """
        logger.info("=" * 50)
        logger.info("PROCESSING CREDIT CARD STATEMENTS")
        logger.info("=" * 50)

        # Get all PDFs from input folder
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
                # Parse transactions
                transactions = self._parse_statement(pdf_file)
                
                if not transactions:
                    logger.warning(f"No transactions found in {pdf_file.name}")
                    self._move(pdf_file, success=False)
                    failed_files.append({"file": pdf_file.name, "error": "No transactions found"})
                    continue
                
                # Check if this statement is a duplicate using snapshot
                is_duplicate, dedup_report = self.deduplicator.is_duplicate(transactions, pdf_file.name)
                
                if is_duplicate:
                    logger.info(f"  ⏭️ {pdf_file.name} → DUPLICATE ({dedup_report['reason']})")
                    duplicate_files.append({
                        "file": pdf_file.name,
                        "reason": dedup_report.get('reason', 'Duplicate detected'),
                        "existing_file": dedup_report.get('existing_file', 'unknown')
                    })
                    self._move(pdf_file, success=True)
                    continue
                
                # Categorize transactions
                if self.auto_categorize:
                    for tx in transactions:
                        tx.category = categorize_transaction(tx.merchant, tx.original_description)
                
                # Save transactions (append to CSV)
                self._save_transactions(transactions, year, month)
                all_transactions.extend(transactions)
                
                # Mark as processed in the deduplicator
                bank = self.billing.detect_bank(pdf_file)
                self.deduplicator.mark_processed(transactions, pdf_file.name, bank)
                
                # Move to processed folder
                self._move(pdf_file, success=True)
                
                logger.info(f"  ✅ {pdf_file.name} → {len(transactions)} new transactions saved")
                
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
            "message": f"Added {len(all_transactions)} new transactions, skipped {len(duplicate_files)} duplicate statements"
        }

    def _move(self, pdf_path: Path, success: bool):
        """Move PDF to processed or failed folder"""
        dest = (self.processed_dir if success else self.failed_dir) / pdf_path.name
        try:
            shutil.move(str(pdf_path), str(dest))
            logger.info(f"Moved {pdf_path.name} to {dest.parent.name}/")
        except Exception as e:
            logger.error(f"Could not move {pdf_path.name}: {e}")

    def _save_transactions(self, transactions: List[Transaction], year: int, month: int):
        """Save transactions to CSV (append only)"""
        out = self.output_dir / f"credit_details_{year}_{month:02d}.csv"
        new = not out.exists()
        fields = ['date', 'bank', 'merchant', 'category', 'amount', 'currency', 'original_description', 'is_credit']
        
        with open(out, 'a', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            if new:
                writer.writeheader()
            for tx in transactions:
                writer.writerow({
                    'date': tx.date,
                    'bank': tx.bank,
                    'merchant': tx.merchant,
                    'category': tx.category,
                    'amount': f"{tx.amount:.2f}",
                    'currency': tx.currency,
                    'original_description': tx.original_description,
                    'is_credit': 'Yes' if tx.is_credit else 'No',
                })
        logger.info(f"Saved {len(transactions)} transactions → {out.name}")
    
    def reset_deduplicator(self):
        """Reset the deduplicator (clear all processed statement hashes)"""
        self.deduplicator.clear()
        logger.info("Deduplicator reset - all statements will be considered new")
    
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
            
            return {
                "status": "success",
                "year": year,
                "month": month,
                "total_transactions": len(transactions),
                "transactions": transactions
            }
        except Exception as e:
            return {"status": "error", "message": str(e)}
    # Add to credit_card_agent.py

    def get_summary_up_to_date(self, year: int = None, month: int = None) -> Dict[str, Any]:
        """Get summary of all credit card transactions up to current date"""
        
        
        # Get USD to CAD rate from settings
        usd_rate = getattr(self.settings, 'credit_cards_usd_to_cad_rate', 1.35)
        summary_generator = CreditCardSummary(self.output_dir, usd_to_cad_rate=usd_rate)
        
        return summary_generator.get_summary_up_to_date(year, month)

    def export_summary(self, year: int = None, month: int = None) -> Path:
        """Export summary to JSON file"""

        
        usd_rate = getattr(self.settings, 'credit_cards_usd_to_cad_rate', 1.35)
        summary_generator = CreditCardSummary(self.output_dir, usd_to_cad_rate=usd_rate)
        
        summary = summary_generator.get_summary_up_to_date(year, month)
        if summary.get('status') == 'success':
            return summary_generator.export_summary(summary)
        return None

__all__ = ['CreditCardAgent']