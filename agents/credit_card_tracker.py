# ai_agent/agents/credit_card_tracker.py
"""
Track which PDF statements have been processed to prevent duplicates at the file level.
"""

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, Optional, Set, Tuple
from typing import Dict, Any, Optional, Set, Tuple, List  # Add List here


logger = logging.getLogger(__name__)


class StatementTracker:
    """
    Tracks which credit card statements have been processed.
    Prevents re-processing the same PDF file.
    """
    
    def __init__(self, tracking_file: Path):
        """
        Initialize the tracker.
        
        Args:
            tracking_file: Path to JSON file that stores processed statements
        """
        self.tracking_file = Path(tracking_file)
        self.processed_statements = self._load_tracking_file()
    
    def _load_tracking_file(self) -> Dict[str, Any]:
        """Load the tracking file with processed statements"""
        if not self.tracking_file.exists():
            return {
                "version": "1.0",
                "statements": {},
                "last_cleanup": datetime.now().isoformat()
            }
        
        try:
            with open(self.tracking_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"Error loading tracking file: {e}")
            return {"version": "1.0", "statements": {}}
    
    def _save_tracking_file(self):
        """Save tracking file"""
        try:
            self.tracking_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.tracking_file, 'w', encoding='utf-8') as f:
                json.dump(self.processed_statements, f, indent=2, default=str)
        except Exception as e:
            logger.error(f"Error saving tracking file: {e}")
    
    def is_processed(self, filename: str, statement_period: Tuple[int, int] = None) -> bool:
        """
        Check if a statement has already been processed.
        
        Args:
            filename: Name of the PDF file
            statement_period: Optional (year, month) of the statement
        
        Returns:
            True if already processed
        """
        # Check by filename
        if filename in self.processed_statements["statements"]:
            logger.info(f"Statement {filename} already processed on {self.processed_statements['statements'][filename]['processed_date']}")
            return True
        
        # Check by statement period if provided
        if statement_period:
            period_key = f"{statement_period[0]}_{statement_period[1]:02d}"
            for file_data in self.processed_statements["statements"].values():
                if file_data.get("statement_period") == period_key:
                    logger.info(f"Statement for period {period_key} already processed as {file_data.get('filename')}")
                    return True
        
        return False
    
    def mark_processed(self, filename: str, statement_period: Tuple[int, int] = None, 
                       bank: str = None, transaction_count: int = 0, total_amount: float = 0):
        """
        Mark a statement as successfully processed.
        
        Args:
            filename: Name of the PDF file
            statement_period: (year, month) of the statement
            bank: Bank name
            transaction_count: Number of transactions extracted
            total_amount: Total amount of transactions
        """
        self.processed_statements["statements"][filename] = {
            "filename": filename,
            "processed_date": datetime.now().isoformat(),
            "statement_period": f"{statement_period[0]}_{statement_period[1]:02d}" if statement_period else None,
            "bank": bank,
            "transaction_count": transaction_count,
            "total_amount": total_amount,
            "status": "success"
        }
        
        self._save_tracking_file()
        logger.info(f"Marked {filename} as processed with {transaction_count} transactions")
    
    def mark_failed(self, filename: str, error: str):
        """
        Mark a statement as failed (will be retried).
        
        Args:
            filename: Name of the PDF file
            error: Error message
        """
        self.processed_statements["statements"][filename] = {
            "filename": filename,
            "processed_date": datetime.now().isoformat(),
            "error": error,
            "status": "failed",
            "retry_count": self.processed_statements["statements"].get(filename, {}).get("retry_count", 0) + 1
        }
        
        self._save_tracking_file()
        logger.warning(f"Marked {filename} as failed: {error}")
    
    def get_unprocessed_files(self, files: List[Path]) -> List[Path]:
        """
        Filter out already processed files.
        
        Args:
            files: List of file paths
        
        Returns:
            List of files that haven't been processed
        """
        unprocessed = []
        for file_path in files:
            if not self.is_processed(file_path.name):
                unprocessed.append(file_path)
            else:
                logger.info(f"Skipping already processed file: {file_path.name}")
        
        return unprocessed
    
    def get_stats(self) -> Dict[str, Any]:
        """Get statistics about processed statements"""
        stats = {
            "total_processed": len(self.processed_statements["statements"]),
            "by_bank": {},
            "by_month": {},
            "total_transactions": 0,
            "total_amount": 0.0
        }
        
        for filename, data in self.processed_statements["statements"].items():
            if data.get("status") == "success":
                bank = data.get("bank", "Unknown")
                stats["by_bank"][bank] = stats["by_bank"].get(bank, 0) + 1
                stats["total_transactions"] += data.get("transaction_count", 0)
                stats["total_amount"] += data.get("total_amount", 0)
                
                period = data.get("statement_period")
                if period:
                    stats["by_month"][period] = stats["by_month"].get(period, 0) + 1
        
        return stats
    
    def cleanup_old_records(self, days_to_keep: int = 365):
        """Remove tracking records older than specified days"""
        from datetime import timedelta
        
        cutoff_date = datetime.now() - timedelta(days=days_to_keep)
        to_remove = []
        
        for filename, data in self.processed_statements["statements"].items():
            processed_date = datetime.fromisoformat(data.get("processed_date", "2000-01-01"))
            if processed_date < cutoff_date:
                to_remove.append(filename)
        
        for filename in to_remove:
            del self.processed_statements["statements"][filename]
            logger.info(f"Removed old tracking record: {filename}")
        
        if to_remove:
            self._save_tracking_file()
        
        return len(to_remove)


class ReceiptTracker(StatementTracker):
    """
    Extended tracker for receipt-level duplicate detection.
    Useful for comparing bank statements against vendor receipts.
    """
    
    def __init__(self, tracking_file: Path):
        super().__init__(tracking_file)
        self.receipt_keys = self._load_receipt_keys()
    
    def _load_receipt_keys(self) -> Set[Tuple[str, str, float]]:
        """Load receipt keys from processed data"""
        keys = set()
        for data in self.processed_statements["statements"].values():
            if data.get("status") == "success":
                # Store unique identifiers for receipts
                for receipt in data.get("receipts", []):
                    key = (receipt.get("date", ""), receipt.get("vendor", ""), receipt.get("amount", 0))
                    keys.add(key)
        return keys
    
    def receipt_exists(self, date: str, merchant: str, amount: float) -> bool:
        """Check if a receipt (from bank statement) already exists"""
        key = (date, merchant, round(amount, 2))
        return key in self.receipt_keys


__all__ = ['StatementTracker', 'ReceiptTracker']