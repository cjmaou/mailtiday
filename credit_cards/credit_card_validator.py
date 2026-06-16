# ai_agent/agents/credit_card_validator.py - Add missing methods

import re
import logging
from typing import List, Tuple, Dict, Any, Optional
from pathlib import Path

from .credit_card_models import Transaction

logger = logging.getLogger(__name__)


class CreditCardValidator:
    """Validate credit card transactions against statement data"""
    
    def __init__(self, tolerance: float = 2.00):
        """
        Initialize validator.
        
        Args:
            tolerance: Allowed variance between transaction total and statement total (default $2.00)
        """
        self.tolerance = tolerance
    
    def validate_transactions(
        self, 
        transactions: List[Transaction], 
        content: str, 
        filename: str
    ) -> Tuple[List[Transaction], Dict[str, Any]]:
        """
        Validate transactions against statement totals and remove duplicates.
        
        Returns:
            Tuple of (validated_transactions, validation_report)
        """
        validation_report = {
            "original_count": len(transactions),
            "duplicates_removed": 0,
            "invalid_removed": 0,
            "total_amount": 0.0,
            "expected_total": None,
            "variance": 0.0,
            "is_valid": True,
            "message": "",
            "warnings": []
        }
        
        # Step 1: Remove duplicates within the batch
        unique_transactions = self._remove_batch_duplicates(transactions, validation_report)
        
        # Step 2: Remove invalid transactions
        clean_transactions = self._remove_invalid_transactions(unique_transactions, validation_report, filename)
        
        # Step 3: Extract expected total from statement
        expected_total = self._extract_statement_total(content, filename)
        
        if expected_total is not None:
            validation_report["expected_total"] = expected_total
            
            # Calculate actual total (charges only)
            actual_total = sum(tx.amount for tx in clean_transactions if not tx.is_credit)
            validation_report["total_amount"] = actual_total
            
            # Calculate variance
            variance = abs(actual_total - expected_total)
            validation_report["variance"] = round(variance, 2)
            
            # Special case: If expected total is 0 (paid off) and actual total > 0
            if expected_total == 0 and actual_total > 0:
                validation_report["is_valid"] = True
                validation_report["message"] = (
                    f"✓ Statement shows $0.00 (balance paid off). Actual transactions: ${actual_total:.2f}"
                )
                logger.info(validation_report["message"])
            # Normal validation with tolerance
            elif variance <= self.tolerance:
                validation_report["is_valid"] = True
                validation_report["message"] = (
                    f"✓ Validation passed. Total: ${actual_total:.2f} vs statement: ${expected_total:.2f} "
                    f"(variance ${variance:.2f} within ${self.tolerance:.2f} tolerance)"
                )
                logger.info(validation_report["message"])
            else:
                validation_report["is_valid"] = False
                validation_report["message"] = (
                    f"✗ Total mismatch: Statement total ${expected_total:.2f} vs "
                    f"transactions total ${actual_total:.2f} (variance ${variance:.2f} exceeds ${self.tolerance:.2f} tolerance)"
                )
                logger.warning(validation_report["message"])
        else:
            validation_report["message"] = "⚠ No statement total found in PDF, skipping total validation"
            logger.debug(validation_report["message"])
        
        return clean_transactions, validation_report
    
    def _remove_batch_duplicates(
        self, 
        transactions: List[Transaction], 
        report: Dict[str, Any]
    ) -> List[Transaction]:
        """Remove EXACT duplicate transactions within the same batch."""
        unique = []
        seen_keys = set()
        
        for tx in transactions:
            # Create a key with ALL identifying fields
            key = (
                tx.date,
                tx.merchant,
                round(tx.amount, 2),
                tx.bank,
                tx.currency
            )
            
            if key not in seen_keys:
                seen_keys.add(key)
                unique.append(tx)
            else:
                report["duplicates_removed"] += 1
                logger.debug(f"Removed EXACT duplicate: {tx.date} {tx.merchant} ${tx.amount}")
        
        return unique
    
    def _remove_invalid_transactions(
        self, 
        transactions: List[Transaction], 
        report: Dict[str, Any],
        filename: str
    ) -> List[Transaction]:
        """Remove transactions that are clearly not valid purchases"""
        valid = []
        
        # Patterns for invalid transactions
        invalid_patterns = [
            r'ELECTRONIC PAYMENT',
            r'PAYMENT.*RECEIVED',
            r'AVAILABLE CREDIT',
            r'INTEREST CHARGE',
            r'LATE FEE',
            r'ANNUAL FEE',
            r'CASH ADVANCE',
            r'BALANCE TRANSFER',
            r'CREDIT LIMIT',
            r'New Balance',
            r'Minimum Payment',
        ]
        
        for tx in transactions:
            is_valid = True
            description_upper = tx.original_description.upper()
            
            # Check against invalid patterns
            for pattern in invalid_patterns:
                if re.search(pattern, description_upper):
                    is_valid = False
                    report["invalid_removed"] += 1
                    logger.debug(f"Removed invalid transaction: {tx.merchant} ${tx.amount} ({pattern})")
                    break
            
            # Check for suspiciously large amounts (over $1000)
            if tx.amount > 1000:
                is_valid = False
                report["invalid_removed"] += 1
                logger.debug(f"Removed large transaction: {tx.merchant} ${tx.amount} (>$1000)")
            
            if is_valid:
                valid.append(tx)
        
        return valid
    
    def _extract_statement_total(self, content: str, filename: str) -> Optional[float]:
        """Extract the statement total/balance from PDF content"""
        
        # Common patterns for statement totals
        patterns = [
            r'New Balance\s*\$?([\d,]+\.\d{2})',
            r'New\s*Balance\s*\$?([\d,]+\.\d{2})',
            r'Total Due\s*\$?([\d,]+\.\d{2})',
            r'Statement Balance\s*\$?([\d,]+\.\d{2})',
            r'Payment Due\s*\$?([\d,]+\.\d{2})',
            r'Amount Due\s*\$?([\d,]+\.\d{2})',
            r'Total Charges\s*\$?([\d,]+\.\d{2})',
            r'NewBalance\s*\$?([\d,]+\.\d{2})',
            r'BALANCE\s*\$?([\d,]+\.\d{2})',
            r'Previous Balance\s*\$?([\d,]+\.\d{2})',
        ]
        
        for pattern in patterns:
            match = re.search(pattern, content, re.IGNORECASE)
            if match:
                amount_str = match.group(1).replace(',', '')
                try:
                    amount = float(amount_str)
                    if amount > 0:
                        logger.info(f"Found statement total: ${amount:.2f} in {filename}")
                        return amount
                except ValueError:
                    continue
        
        # For Capital One specific
        if 'capital' in filename.lower():
            patterns_capone = [
                r'New\s*Balance\s*\$?([\d,]+\.\d{2})',
                r'NewBalance\s*\$?([\d,]+\.\d{2})',
                r'New Balance\s+\$?([\d,]+\.\d{2})',
            ]
            for pattern in patterns_capone:
                match = re.search(pattern, content, re.IGNORECASE)
                if match:
                    amount_str = match.group(1).replace(',', '')
                    try:
                        amount = float(amount_str)
                        logger.info(f"Found Capital One statement total: ${amount:.2f}")
                        return amount
                    except ValueError:
                        continue
        
        logger.debug(f"Could not find statement total in {filename}")
        return None


class DuplicateChecker:
    """Check for duplicates against existing CSV data"""
    
    def __init__(self, csv_path: Path):
        self.csv_path = csv_path
        self.existing_keys = self._load_existing_keys()
    
    def _load_existing_keys(self) -> set:
        """Load existing transaction keys from CSV"""
        import csv
        existing_keys = set()
        
        if not self.csv_path.exists():
            return existing_keys
        
        try:
            with open(self.csv_path, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    key = (
                        row.get('date', ''),
                        row.get('merchant', ''),
                        round(float(row.get('amount', 0)), 2),
                        row.get('bank', ''),
                        row.get('currency', '')
                    )
                    existing_keys.add(key)
            logger.info(f"Loaded {len(existing_keys)} existing transactions from {self.csv_path.name}")
        except Exception as e:
            logger.warning(f"Error loading existing transactions: {e}")
        
        return existing_keys
    
    def is_duplicate(self, transaction: Transaction) -> bool:
        """Check if transaction already exists in CSV"""
        key = (
            transaction.date,
            transaction.merchant,
            round(transaction.amount, 2),
            transaction.bank,
            transaction.currency
        )
        return key in self.existing_keys
    
    def filter_new_transactions(self, transactions: List[Transaction]) -> Tuple[List[Transaction], int]:
        """Filter out duplicates and return only new transactions"""
        new_transactions = []
        duplicate_count = 0
        
        for tx in transactions:
            if self.is_duplicate(tx):
                duplicate_count += 1
                logger.debug(f"Duplicate skipped: {tx.date} {tx.merchant} ${tx.amount}")
            else:
                new_transactions.append(tx)
                key = (
                    tx.date,
                    tx.merchant,
                    round(tx.amount, 2),
                    tx.bank,
                    tx.currency
                )
                self.existing_keys.add(key)
        
        return new_transactions, duplicate_count


__all__ = ['CreditCardValidator', 'DuplicateChecker']