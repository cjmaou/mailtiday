# ai_agent/agents/credit_card_snapshot.py
"""
Snapshot-based duplicate detection for credit card statements.
Compares a sample of transactions to determine if a statement has been processed.
"""

import csv
import hashlib
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any, Set, Tuple, Optional

from .credit_card_models import Transaction

logger = logging.getLogger(__name__)


class SnapshotDeduplicator:
    """
    Detects duplicates by comparing a snapshot (sample) of transactions.
    Uses a separate tracking file to store hashes of processed statements.
    This avoids matching against partial data from the CSV.
    """
    
    def __init__(self, tracking_file: Path, sample_size: int = 3, match_threshold: float = 0.7):
        """
        Initialize the snapshot deduplicator.
        
        Args:
            tracking_file: Path to JSON file for storing processed statement hashes
            sample_size: Number of transactions to sample (default 3)
            match_threshold: Percentage of samples that must match to consider duplicate (0.7 = 70%)
        """
        self.tracking_file = Path(tracking_file)
        self.sample_size = sample_size
        self.match_threshold = match_threshold
        self.processed_hashes = self._load_processed_hashes()
        
        logger.info(f"SnapshotDeduplicator: loaded {len(self.processed_hashes)} processed statement hashes")
    
    def _load_processed_hashes(self) -> Dict[str, Dict]:
        """Load processed statement hashes from tracking file"""
        if not self.tracking_file.exists():
            return {}
        
        try:
            with open(self.tracking_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"Error loading tracking file: {e}")
            return {}
    
    def _save_processed_hashes(self):
        """Save processed statement hashes to tracking file"""
        try:
            self.tracking_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.tracking_file, 'w', encoding='utf-8') as f:
                json.dump(self.processed_hashes, f, indent=2, default=str)
        except Exception as e:
            logger.error(f"Error saving tracking file: {e}")
    
    def _create_snapshot_hash(self, transactions: List[Transaction]) -> str:
        """
        Create a unique hash for the statement based on a snapshot of transactions.
        Uses first N, last N, and total amount for a reliable fingerprint.
        """
        if not transactions:
            return ""
        
        # Sort transactions by date for consistency
        sorted_tx = sorted(transactions, key=lambda x: x.date)
        
        # Create snapshot components
        snapshot_data = []
        
        # First N transactions
        for i in range(min(self.sample_size, len(sorted_tx))):
            tx = sorted_tx[i]
            snapshot_data.append(f"{tx.date}|{tx.merchant[:20]}|{round(tx.amount, 2)}")
        
        # Last N transactions
        for i in range(max(0, len(sorted_tx) - self.sample_size), len(sorted_tx)):
            tx = sorted_tx[i]
            snapshot_data.append(f"{tx.date}|{tx.merchant[:20]}|{round(tx.amount, 2)}")
        
        # Total amount and transaction count
        total_amount = sum(tx.amount for tx in sorted_tx)
        snapshot_data.append(f"total:{round(total_amount, 2)}")
        snapshot_data.append(f"count:{len(sorted_tx)}")
        
        # Create hash
        hash_string = "|".join(snapshot_data)
        return hashlib.md5(hash_string.encode()).hexdigest()
    
    def is_duplicate(self, transactions: List[Transaction], filename: str = None) -> Tuple[bool, Dict[str, Any]]:
        """
        Determine if a statement is a duplicate by comparing its snapshot hash.
        
        Returns:
            Tuple of (is_duplicate, report)
        """
        if not transactions:
            return False, {"reason": "No transactions", "is_duplicate": False}
        
        # Create hash for this statement
        statement_hash = self._create_snapshot_hash(transactions)
        
        # Check if this exact hash exists
        if statement_hash in self.processed_hashes:
            existing = self.processed_hashes[statement_hash]
            logger.info(f"DUPLICATE DETECTED: Hash {statement_hash[:8]} matches {existing.get('filename', 'unknown')}")
            return True, {
                "is_duplicate": True,
                "reason": f"Statement already processed on {existing.get('date', 'unknown')}",
                "hash": statement_hash[:8],
                "existing_file": existing.get('filename', 'unknown')
            }
        
        # Not a duplicate
        return False, {
            "is_duplicate": False,
            "reason": "New statement",
            "hash": statement_hash[:8]
        }
    
    def mark_processed(self, transactions: List[Transaction], filename: str, bank: str = None):
        """Mark a statement as successfully processed"""
        if not transactions:
            return
        
        statement_hash = self._create_snapshot_hash(transactions)
        
        self.processed_hashes[statement_hash] = {
            "filename": filename,
            "date": datetime.now().isoformat(),
            "bank": bank,
            "transaction_count": len(transactions),
            "total_amount": sum(tx.amount for tx in transactions),
            "hash": statement_hash
        }
        
        self._save_processed_hashes()
        logger.info(f"Marked {filename} as processed (hash: {statement_hash[:8]})")
    
    def clear(self):
        """Clear all processed hashes (for testing/reset)"""
        self.processed_hashes = {}
        self._save_processed_hashes()
        logger.info("Cleared all processed statement hashes")


__all__ = ['SnapshotDeduplicator']