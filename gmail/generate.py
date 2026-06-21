# ai_agent/gmail/generate.py - Updated imports and JSON receipt generation

"""Generate receipt files from bank transaction emails using Chain of Responsibility pattern."""
import logging
import re
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional, List, Any
from abc import ABC, abstractmethod

from .state import GmailState
from .helpers import (
    get_header, get_email_body,
    extract_transaction_with_llm,
    mark_email_read, extract_amount_from_text
)
from credit_cards.bank_registry import get_bank_handler

logger = logging.getLogger(__name__)


# ============================================================================
# Chain of Responsibility Pattern
# ============================================================================

class TransactionHandler(ABC):
    """Abstract handler for transaction processing."""
    
    def __init__(self):
        self._next_handler: Optional['TransactionHandler'] = None
    
    def set_next(self, handler: 'TransactionHandler') -> 'TransactionHandler':
        """Set the next handler in the chain."""
        self._next_handler = handler
        return handler
    
    def handle(self, context: 'TransactionContext') -> bool:
        """
        Handle the transaction or pass to next handler.
        Returns True if handled, False if should be skipped.
        """
        result = self._process(context)
        
        if result is False:
            # Skip this transaction (stop processing)
            return False
        
        if self._next_handler:
            return self._next_handler.handle(context)
        
        # All handlers passed, transaction is valid
        return True
    
    @abstractmethod
    def _process(self, context: 'TransactionContext') -> Optional[bool]:
        """
        Process the transaction.
        Return False to skip the transaction.
        Return None/True to continue to next handler.
        """
        pass


class TransactionContext:
    """Context object passed through the chain."""
    
    def __init__(self, item: Dict, gmail_agent, settings, llm_client):
        self.item = item
        self.gmail_agent = gmail_agent
        self.settings = settings
        self.llm_client = llm_client
        
        # Extracted data
        self.email_id: str = ""
        self.sender: str = ""
        self.subject: str = ""
        self.body: str = ""
        self.bank_handler = None
        self.bank_code: str = ""
        self.vendor: str = ""
        self.amount: float = 0.0
        self.date: str = ""
        self.card: str = ""
        self.description: str = ""
        self.transaction_type: str = ""
        self.extracted: Dict = {}
        
        # Result
        self.receipt_path: Optional[str] = None
        self.should_skip: bool = False
        self.skip_reason: str = ""
        self.marked_read: bool = False
    
    def mark_skip(self, reason: str):
        """Mark this transaction to be skipped."""
        self.should_skip = True
        self.skip_reason = reason
        logger.info(f"⏭️ Skipping: {reason}")
    
    def mark_read(self):
        """Mark email as read."""
        # Only mark if we have a valid email_id
        if not self.marked_read and self.email_id and self.email_id != "unknown" and self.email_id != "":
            if mark_email_read(self.gmail_agent.service, self.email_id):
                self.marked_read = True
                logger.info(f"📧 Marked email {self.email_id[:10]}... as read")
            else:
                logger.error(f"❌ Failed to mark email {self.email_id[:10]}... as read")
        else:
            if not self.email_id or self.email_id == "unknown" or self.email_id == "":
                logger.debug(f"Skipping mark_read: invalid email_id '{self.email_id}'")


# ============================================================================
# Concrete Handlers
# ============================================================================

class ActionFilterHandler(TransactionHandler):
    """Skip if action is not 'generate'."""
    
    def _process(self, context: TransactionContext) -> Optional[bool]:
        action = context.item.get("action", "")
        
        # Skip anything that's not 'generate' (including 'read', 'keep', 'download')
        if action != "generate":
            context.mark_skip(f"action={action} (not 'generate')")
            # DO NOT mark as read here - let unimportant.py handle it
            # The email_id might be empty at this point
            return False
        return None


class NotificationEmailHandler(TransactionHandler):
    """Skip notification emails with no transaction amount."""
    
    NOTIFICATION_PHRASES = [
        'trade confirmation(s) are now available',
        'documents section of our secure online platform',
        'trade confirmation(s) are now available for review',
        'your statement is ready',
        'no transaction amount',
        'document available',
    ]
    
    def _process(self, context: TransactionContext) -> Optional[bool]:
        body_lower = context.body.lower() if context.body else ""
        
        for phrase in self.NOTIFICATION_PHRASES:
            if phrase in body_lower:
                context.mark_skip(f"Notification email: '{phrase}'")
                context.mark_read()
                return False
        return None


class EmailContentExtractor(TransactionHandler):
    """Extract email content and headers."""
    
    def _process(self, context: TransactionContext) -> Optional[bool]:
        msg = context.item.get("msg", {})
        # Get email_id from the item directly first, then from msg
        context.email_id = context.item.get("id", "") or msg.get("id", "unknown")
        context.sender = get_header(msg, "From")
        context.subject = get_header(msg, "Subject")
        context.body = get_email_body(msg, 4000)
        
        logger.debug(f"Processing email: {context.email_id[:10] if context.email_id else 'NO_ID'}... - {context.subject[:50]}")
        return None


class RBCAmountExtractor(TransactionHandler):
    """Special handler for RBC emails with 'Purchase Amount:' field."""
    
    def _process(self, context: TransactionContext) -> Optional[bool]:
        # Check if this is an RBC email
        if 'rbc' in context.sender.lower() or 'rbc' in context.body.lower():
            # Look for "Purchase Amount: $XXX.XX" pattern
            purchase_amount_match = re.search(r'Purchase Amount:\s*\$?\s*(\d+\.\d{2})', context.body, re.IGNORECASE)
            if purchase_amount_match:
                amount = float(purchase_amount_match.group(1))
                logger.info(f"RBC Purchase Amount found: ${amount}")
                context.amount = amount
            
            # Look for "Transaction Description:" for vendor
            desc_match = re.search(r'Transaction Description:\s*(.+?)(?:\n|$)', context.body, re.IGNORECASE)
            if desc_match:
                vendor = desc_match.group(1).strip()
                # Clean up WWW prefix if present
                if vendor.startswith('WWW '):
                    vendor = vendor[4:]
                if vendor:
                    logger.info(f"RBC Transaction Description found: {vendor}")
                    context.vendor = vendor
        
        return None


class BankHandlerExtractor(TransactionHandler):
    """Try to extract using bank-specific handlers."""
    
    def _process(self, context: TransactionContext) -> Optional[bool]:
        context.bank_handler = get_bank_handler(context.sender, context.subject, context.body)
        
        if context.bank_handler:
            extracted = context.bank_handler.llm_extract(
                context.sender, context.subject, context.body, context.llm_client
            )
            if not extracted:
                extracted = context.bank_handler.extract_transaction(
                    context.sender, context.subject, context.body
                )
            context.extracted = extracted
            context.bank_code = context.bank_handler.get_bank_code()
            logger.info(f"Using {context.bank_handler.bank_name} handler")
        else:
            logger.info(f"No bank handler found, using LLM extraction")
            context.extracted = extract_transaction_with_llm(
                context.sender, context.subject, context.body, context.llm_client
            )
            context.bank_code = "LLM"
        
        # Apply extracted values (but don't override if already set by RBC handler)
        if context.amount == 0:
            context.amount = context.extracted.get("amount") or context.item.get("amount", 0)
        if not context.vendor:
            context.vendor = context.extracted.get("vendor") or context.item.get("vendor", "")
        if not context.date:
            context.date = context.extracted.get("date") or context.item.get("date", "")
        if not context.card:
            context.card = context.extracted.get("card_last4") or context.item.get("card_last4", "0000")
        
        # Try to convert to float
        try:
            context.amount = float(context.amount)
        except (ValueError, TypeError):
            context.amount = 0
        
        return None


class AmountValidationHandler(TransactionHandler):
    """Validate and retry amount extraction."""
    
    def _process(self, context: TransactionContext) -> Optional[bool]:
        # If amount is still 0, try regex extraction
        if context.amount <= 0:
            context.amount = extract_amount_from_text(context.body)
            if context.amount > 0:
                logger.info(f"Regex extracted amount: ${context.amount:.2f}")
        
        # Retry with more content if amount is 0
        if context.amount <= 0:
            logger.info(f"Amount is 0, retrying with full body for {context.email_id[:10] if context.email_id else 'NO_ID'}...")
            msg = context.item.get("msg", {})
            full_body = get_email_body(msg, 8000)
            extracted = extract_transaction_with_llm(
                context.sender, context.subject, full_body, context.llm_client, max_body_chars=6000
            )
            context.amount = extracted.get("amount", 0)
            if context.amount > 0:
                context.vendor = extracted.get("vendor") or context.vendor
                context.date = extracted.get("date") or context.date
                context.card = extracted.get("card_last4") or context.card
                logger.info(f"Retry succeeded: amount=${context.amount:.2f}")
        
        return None


class ZeroAmountHandler(TransactionHandler):
    """Skip transactions with zero amount."""
    
    def _process(self, context: TransactionContext) -> Optional[bool]:
        if context.amount <= 0:
            context.mark_skip(f"No amount found (amount={context.amount})")
            context.mark_read()
            return False
        return None


class TradeConfirmationHandler(TransactionHandler):
    """Skip trade confirmation emails (amount=1 with no currency)."""
    
    TRADE_KEYWORDS = ['share', 'quantity', 'units', 'trade confirmation', 'executed', 'order filled', 'national bank direct brokerage']
    
    def _process(self, context: TransactionContext) -> Optional[bool]:
        # Skip if amount is exactly 1 (often shares, not dollars)
        if context.amount == 1.0 or context.amount == 1:
            body_lower = context.body.lower() if context.body else ""
            
            # Check for trade keywords
            if any(keyword in body_lower for keyword in self.TRADE_KEYWORDS):
                # Also verify no currency symbol present
                has_currency = re.search(r'\$\s*\d+\.\d{2}', context.body) if context.body else False
                if not has_currency:
                    context.mark_skip(f"Trade confirmation (amount={context.amount}, no currency)")
                    context.mark_read()
                    return False
        
        return None


class DuplicateCheckHandler(TransactionHandler):
    """Skip duplicate transactions."""
    
    def _process(self, context: TransactionContext) -> Optional[bool]:
        expenses_file = Path(context.settings.expenses_dir) / f"expenses_{datetime.now().strftime('%Y_m')}.csv"
        
        if not expenses_file.exists():
            return None
        
        try:
            with open(expenses_file, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    # Convert to float for comparison
                    try:
                        row_amount = float(row.get('amount', 0))
                    except (ValueError, TypeError):
                        continue
                    
                    if (abs(row_amount - context.amount) < 0.01 and
                        row.get('vendor', '').lower() == context.vendor.lower() and
                        row.get('card_last4') == context.card and
                        row.get('date') == context.date):
                        context.mark_skip(f"Duplicate: {context.vendor} ${context.amount} on {context.date}")
                        context.mark_read()
                        return False
        except Exception as e:
            logger.warning(f"Error checking duplicates: {e}")
        
        return None


# ============================================================================
# UPDATED: ReceiptGenerator - Write JSON instead of TXT
# ============================================================================

class ReceiptGenerator(TransactionHandler):
    """Generate the receipt file as JSON."""
    
    def _process(self, context: TransactionContext) -> Optional[bool]:
        receipts_dir = Path(context.settings.receipts_dir)
        receipts_dir.mkdir(parents=True, exist_ok=True)
        
        # Clean vendor name for filename
        if context.vendor is None:
            context.vendor = "Unknown"
        clean_vendor = re.sub(r'[^A-Za-z0-9]', '_', str(context.vendor))[:30]
        clean_vendor = re.sub(r'_+', '_', clean_vendor).strip('_')
        
        if not clean_vendor:
            clean_vendor = "Unknown"
        
        # Format date
        try:
            date_obj = datetime.strptime(context.date[:10], '%Y-%m-%d')
            date_str = date_obj.strftime('%Y%m%d')
        except (ValueError, TypeError):
            date_str = datetime.now().strftime('%Y%m%d')
        
        # Generate receipt number (matches the format in expense-rbc.json)
        # Format: BANKYYYYMMDD-XXXX-AMOUNT
        receipt_number = f"{context.bank_code}{date_str}-{context.card if context.card != '0000' else '****'}-{int(context.amount * 100):03d}"
        
        # Create filename with .json extension
        filename = f"{context.bank_code}-{clean_vendor}_{date_str}.json"
        filename = re.sub(r'_{2,}', '_', filename)
        filepath = receipts_dir / filename
        
        # Handle duplicates
        counter = 1
        while filepath.exists():
            filename = f"{context.bank_code}-{clean_vendor}_{date_str}_{counter}.json"
            filepath = receipts_dir / filename
            counter += 1
        
        # ============================================================
        # JSON receipt structure (matches expense-rbc.json schema)
        # ============================================================
        receipt_data = {
            "receiptNumber": receipt_number,
            "type": context.transaction_type.upper() if context.transaction_type else "PURCHASE",
            "vendor": context.vendor,
            "date": context.date[:10],  # Ensure YYYY-MM-DD format
            "amount": round(context.amount, 2),
            "card": f"****{context.card}" if context.card != '0000' else "****",
            "description": context.description if context.description else None,
            "metadata": {
                "extractionMethod": context.bank_handler.bank_name if context.bank_handler else "LLM (Generic)",
                "generated": datetime.now().isoformat() + "Z",
                "originalEmail": context.subject if context.subject else "Unknown",
                "bankCode": context.bank_code,
                "emailId": context.email_id
            }
        }
        
        # Write JSON file
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(receipt_data, f, indent=2, ensure_ascii=False)
        
        context.receipt_path = str(filepath)
        
        logger.info(f"✅ Generated JSON receipt: {filename} (${context.amount:.2f}) - Receipt #: {receipt_number}")
        
        # Mark email as read
        context.mark_read()
        
        return None


# ============================================================================
# Chain Builder
# ============================================================================

class TransactionProcessor:
    """Build and execute the chain of responsibility."""
    
    def __init__(self, gmail_agent, settings, llm_client):
        self.gmail_agent = gmail_agent
        self.settings = settings
        self.llm_client = llm_client
        
        # Build the chain
        self._chain = self._build_chain()
    
    def _build_chain(self):
        """Build the handler chain."""
        action_filter = ActionFilterHandler()
        notification_filter = NotificationEmailHandler()
        email_extractor = EmailContentExtractor()
        rbc_extractor = RBCAmountExtractor()
        bank_extractor = BankHandlerExtractor()
        amount_validator = AmountValidationHandler()
        zero_amount_filter = ZeroAmountHandler()
        trade_filter = TradeConfirmationHandler()
        duplicate_filter = DuplicateCheckHandler()
        receipt_gen = ReceiptGenerator()
        
        # Link them in order (proper chaining)
        action_filter.set_next(notification_filter)
        notification_filter.set_next(email_extractor)
        email_extractor.set_next(rbc_extractor)
        rbc_extractor.set_next(bank_extractor)
        bank_extractor.set_next(amount_validator)
        amount_validator.set_next(zero_amount_filter)
        zero_amount_filter.set_next(trade_filter)
        trade_filter.set_next(duplicate_filter)
        duplicate_filter.set_next(receipt_gen)
        
        return action_filter
    
    def process_item(self, item: Dict) -> Dict:
        """Process a single email item (synchronous version)."""
        context = TransactionContext(item, self.gmail_agent, self.settings, self.llm_client)
        
        # Run through the chain
        is_valid = self._chain.handle(context)
        
        if context.should_skip:
            logger.info(f"⏭️ {context.skip_reason}")
            return None
        
        if context.receipt_path:
            return {
                "vendor": context.vendor,
                "amount": context.amount,
                "path": context.receipt_path,
                "bank": context.bank_code,
                "type": context.transaction_type
            }
        
        return None


# ============================================================================
# Node Factory (backward compatible)
# ============================================================================

def create_generate_node(settings, gmail_agent, llm_client):
    """Create node that generates receipts using Chain of Responsibility."""
    
    def generate_receipts(state: GmailState) -> Dict:
        logger.info("gmail.generate › generating receipts from bank transactions (Chain of Responsibility)")
        
        processor = TransactionProcessor(gmail_agent, settings, llm_client)
        
        generated = []
        paths = list(state.get("receipt_paths", []))
        
        for item in state.get("classified", []):
            try:
                result = processor.process_item(item)
                if result:
                    generated.append(result)
                    paths.append(result["path"])
            except Exception as e:
                logger.error(f"Error processing item: {e}", exc_info=True)
        
        return {"generated_receipts": generated, "receipt_paths": paths}
    
    return generate_receipts