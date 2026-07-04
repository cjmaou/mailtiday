# ai_agent/gmail/generate.py - Updated with category validation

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
        self._next_handler = handler
        return handler
    
    def handle(self, context: 'TransactionContext') -> bool:
        result = self._process(context)
        
        if result is False:
            return False
        
        if self._next_handler:
            return self._next_handler.handle(context)
        
        return True
    
    @abstractmethod
    def _process(self, context: 'TransactionContext') -> Optional[bool]:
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
        
        # ✅ CATEGORY from LLM
        self.category: str = item.get("primary_category", "")
        self.action: str = item.get("action", "")
        self.reason: str = item.get("reason", "")
        
        # Result
        self.receipt_path: Optional[str] = None
        self.should_skip: bool = False
        self.skip_reason: str = ""
        self.marked_read: bool = False
    
    def mark_skip(self, reason: str):
        self.should_skip = True
        self.skip_reason = reason
        logger.info(f"⏭️ Skipping: {reason}")
    
    def mark_read(self):
        if not self.marked_read and self.email_id and self.email_id != "unknown" and self.email_id != "":
            if mark_email_read(self.gmail_agent.service, self.email_id):
                self.marked_read = True
                logger.info(f"📧 Marked email {self.email_id[:10]}... as read")
            else:
                logger.error(f"❌ Failed to mark email {self.email_id[:10]}... as read")


# ============================================================================
# ✅ NEW: Category Validation Handler - Check LLM Category First
# ============================================================================

class CategoryValidationHandler(TransactionHandler):
    """
    ✅ Check the LLM category before processing.
    Only FINANCE_TRANSACTION with amount should generate expenses.
    """
    
    def _process(self, context: TransactionContext) -> Optional[bool]:
        category = context.category
        action = context.action
        amount = context.item.get("amount", 0)
        
        # ✅ Only proceed if category is FINANCE_TRANSACTION and action is generate
        if category == "FINANCE_TRANSACTION" and action == "generate" and amount > 0:
            logger.info(f"✅ Valid transaction: {category} action={action} amount=${amount}")
            return None  # Continue processing
        
        # ❌ Skip everything else
        if category == "FINANCE_INVESTMENT_ALERT":
            context.mark_skip(f"Investment alert - category={category} (should be READ, not GENERATE)")
            context.mark_read()
            return False
        
        if category == "MARKETING":
            context.mark_skip(f"Marketing email - category={category}")
            context.mark_read()
            return False
        
        if category == "FINANCE_BILL_DUE":
            context.mark_skip(f"Bill due - category={category} (not a purchase)")
            context.mark_read()
            return False
        
        if category == "ACCOUNT_SECURITY":
            context.mark_skip(f"Security alert - category={category}")
            context.mark_read()
            return False
        
        # Generic skip for any other category
        context.mark_skip(f"Not a purchase transaction: category={category}, action={action}")
        context.mark_read()
        return False


# ============================================================================
# Original Handlers (Keep but they now run AFTER category check)
# ============================================================================

class ActionFilterHandler(TransactionHandler):
    """Skip if action is not 'generate'."""
    
    def _process(self, context: TransactionContext) -> Optional[bool]:
        action = context.action
        if action != "generate":
            context.mark_skip(f"action={action} (not 'generate')")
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
        context.email_id = context.item.get("id", "") or msg.get("id", "unknown")
        context.sender = get_header(msg, "From")
        context.subject = get_header(msg, "Subject")
        context.body = get_email_body(msg, 4000)
        logger.debug(f"Processing email: {context.email_id[:10] if context.email_id else 'NO_ID'}...")
        return None


class RBCAmountExtractor(TransactionHandler):
    """Special handler for RBC emails with 'Purchase Amount:' field."""
    
    def _process(self, context: TransactionContext) -> Optional[bool]:
        if 'rbc' in context.sender.lower() or 'rbc' in context.body.lower():
            purchase_amount_match = re.search(r'Purchase Amount:\s*\$?\s*(\d+\.\d{2})', context.body, re.IGNORECASE)
            if purchase_amount_match:
                amount = float(purchase_amount_match.group(1))
                logger.info(f"RBC Purchase Amount found: ${amount}")
                context.amount = amount
            
            desc_match = re.search(r'Transaction Description:\s*(.+?)(?:\n|$)', context.body, re.IGNORECASE)
            if desc_match:
                vendor = desc_match.group(1).strip()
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
        
        if context.amount == 0:
            context.amount = context.extracted.get("amount") or context.item.get("amount", 0)
        if not context.vendor:
            context.vendor = context.extracted.get("vendor") or context.item.get("vendor", "")
        if not context.date:
            context.date = context.extracted.get("date") or context.item.get("date", "")
        if not context.card:
            context.card = context.extracted.get("card_last4") or context.item.get("card_last4", "0000")
        
        try:
            context.amount = float(context.amount)
        except (ValueError, TypeError):
            context.amount = 0
        
        return None


class AmountValidationHandler(TransactionHandler):
    """Validate and retry amount extraction."""
    
    def _process(self, context: TransactionContext) -> Optional[bool]:
        if context.amount <= 0:
            context.amount = extract_amount_from_text(context.body)
            if context.amount > 0:
                logger.info(f"Regex extracted amount: ${context.amount:.2f}")
        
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


class ReceiptGenerator(TransactionHandler):
    """Generate the receipt file as JSON."""
    
    def _process(self, context: TransactionContext) -> Optional[bool]:
        receipts_dir = Path(context.settings.receipts_dir)
        receipts_dir.mkdir(parents=True, exist_ok=True)
        
        if context.vendor is None:
            context.vendor = "Unknown"
        clean_vendor = re.sub(r'[^A-Za-z0-9]', '_', str(context.vendor))[:30]
        clean_vendor = re.sub(r'_+', '_', clean_vendor).strip('_')
        
        if not clean_vendor:
            clean_vendor = "Unknown"
        
        try:
            date_obj = datetime.strptime(context.date[:10], '%Y-%m-%d')
            date_str = date_obj.strftime('%Y%m%d')
        except (ValueError, TypeError):
            date_str = datetime.now().strftime('%Y%m%d')
        
        receipt_number = f"{context.bank_code}{date_str}-{context.card if context.card != '0000' else '****'}-{int(context.amount * 100):03d}"
        
        filename = f"{context.bank_code}-{clean_vendor}_{date_str}.json"
        filename = re.sub(r'_{2,}', '_', filename)
        filepath = receipts_dir / filename
        
        counter = 1
        while filepath.exists():
            filename = f"{context.bank_code}-{clean_vendor}_{date_str}_{counter}.json"
            filepath = receipts_dir / filename
            counter += 1
        
        receipt_data = {
            "receiptNumber": receipt_number,
            "type": context.transaction_type.upper() if context.transaction_type else "PURCHASE",
            "vendor": context.vendor,
            "date": context.date[:10],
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
        
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(receipt_data, f, indent=2, ensure_ascii=False)
        
        context.receipt_path = str(filepath)
        logger.info(f"✅ Generated JSON receipt: {filename} (${context.amount:.2f}) - Receipt #: {receipt_number}")
        context.mark_read()
        
        return None


# ============================================================================
# ✅ UPDATED: Chain Builder - Category Validation First
# ============================================================================

class TransactionProcessor:
    """Build and execute the chain of responsibility."""
    
    def __init__(self, gmail_agent, settings, llm_client):
        self.gmail_agent = gmail_agent
        self.settings = settings
        self.llm_client = llm_client
        self._chain = self._build_chain()
    
    def _build_chain(self):
        """Build the handler chain with CategoryValidation FIRST."""
        # ✅ Category validation must be FIRST
        category_validator = CategoryValidationHandler()
        
        # Then the rest
        action_filter = ActionFilterHandler()
        notification_filter = NotificationEmailHandler()
        email_extractor = EmailContentExtractor()
        rbc_extractor = RBCAmountExtractor()
        bank_extractor = BankHandlerExtractor()
        amount_validator = AmountValidationHandler()
        zero_amount_filter = ZeroAmountHandler()
        duplicate_filter = DuplicateCheckHandler()
        receipt_gen = ReceiptGenerator()
        
        # ✅ Chain order: Category validation FIRST, then the rest
        category_validator.set_next(action_filter)
        action_filter.set_next(notification_filter)
        notification_filter.set_next(email_extractor)
        email_extractor.set_next(rbc_extractor)
        rbc_extractor.set_next(bank_extractor)
        bank_extractor.set_next(amount_validator)
        amount_validator.set_next(zero_amount_filter)
        zero_amount_filter.set_next(duplicate_filter)
        duplicate_filter.set_next(receipt_gen)
        
        return category_validator
    
    def process_item(self, item: Dict) -> Dict:
        context = TransactionContext(item, self.gmail_agent, self.settings, self.llm_client)
        
        # ✅ Log the category before processing
        logger.info(f"📊 Processing: category={context.category}, action={context.action}")
        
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
# Node Factory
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