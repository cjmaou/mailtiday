# ai_agent/gmail/generate.py - Simplified: Only FINANCE_TRANSACTION generates expenses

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
from .classify import PURCHASE_CATEGORIES

logger = logging.getLogger(__name__)


# ============================================================================
# Transaction Context
# ============================================================================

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
        self.bank_code: str = "GEN"
        self.vendor: str = ""
        self.amount: float = 0.0
        self.date: str = ""
        self.card: str = ""
        self.description: str = ""
        self.transaction_type: str = ""
        
        # Category from LLM
        self.category: str = item.get("primary_category", "")
        self.action: str = item.get("action", "")
        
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
        if not self.marked_read and self.email_id and self.email_id != "unknown":
            if mark_email_read(self.gmail_agent.service, self.email_id):
                self.marked_read = True
                logger.info(f"📧 Marked email {self.email_id[:10]}... as read")


# ============================================================================
# Handler: Category Validation (Only FINANCE_TRANSACTION generates)
# ============================================================================

class CategoryValidationHandler:
    """Only allow FINANCE_TRANSACTION with action=generate and amount>0."""
    
    def handle(self, context: TransactionContext) -> bool:
        category = context.category
        action = context.action
        amount = context.item.get("amount", 0)
        
        # ✅ Only FINANCE_TRANSACTION with generate and amount > 0
        if category == "FINANCE_TRANSACTION" and action == "generate" and amount > 0:
            logger.info(f"✅ Valid purchase: {category} amount=${amount}")
            return self._process_purchase(context)
        
        # ❌ Everything else: mark as read (no expense)
        context.mark_skip(f"Category: {category}, action: {action} → READ (no expense)")
        context.mark_read()
        return False
    
    def _process_purchase(self, context: TransactionContext) -> bool:
        """Process a valid purchase and generate receipt."""
        # Extract content
        msg = context.item.get("msg", {})
        context.email_id = context.item.get("id", "") or msg.get("id", "unknown")
        context.sender = get_header(msg, "From")
        context.subject = get_header(msg, "Subject")
        context.body = get_email_body(msg, 4000)
        
        # Extract amount (already in context from classify)
        context.amount = context.item.get("amount", 0)
        context.vendor = context.item.get("vendor", "Unknown")
        context.date = context.item.get("date", "")
        context.card = context.item.get("card_last4", "0000")
        context.description = context.item.get("description", "")
        
        # Fallback: try to extract if missing
        if context.amount <= 0:
            context.amount = extract_amount_from_text(context.body)
            if context.amount > 0:
                logger.info(f"💰 Regex fallback extracted amount: ${context.amount:.2f}")
        
        if not context.vendor or context.vendor == "Unknown":
            # Try LLM extraction
            extracted = extract_transaction_with_llm(
                context.sender, context.subject, context.body, context.llm_client
            )
            if extracted.get("vendor"):
                context.vendor = extracted.get("vendor")
            if extracted.get("amount", 0) > 0:
                context.amount = extracted.get("amount")
        
        # Generate receipt
        return self._generate_receipt(context)
    
    def _generate_receipt(self, context: TransactionContext) -> bool:
        """Generate the receipt JSON file."""
        if context.amount <= 0:
            context.mark_skip(f"No amount found (amount={context.amount})")
            context.mark_read()
            return False
        
        receipts_dir = Path(context.settings.receipts_dir)
        receipts_dir.mkdir(parents=True, exist_ok=True)
        
        # Clean vendor name
        clean_vendor = re.sub(r'[^A-Za-z0-9]', '_', str(context.vendor))[:30]
        clean_vendor = re.sub(r'_+', '_', clean_vendor).strip('_') or "Unknown"
        
        # Format date
        try:
            date_obj = datetime.strptime(context.date[:10], '%Y-%m-%d')
            date_str = date_obj.strftime('%Y%m%d')
        except (ValueError, TypeError):
            date_str = datetime.now().strftime('%Y%m%d')
        
        # Generate receipt number
        card_suffix = context.card if context.card != '0000' else '****'
        receipt_number = f"GEN{date_str}-{card_suffix}-{int(context.amount * 100):03d}"
        
        # Filename
        filename = f"GEN-{clean_vendor}_{date_str}.json"
        filename = re.sub(r'_{2,}', '_', filename)
        filepath = receipts_dir / filename
        
        # Handle duplicates
        counter = 1
        while filepath.exists():
            filename = f"GEN-{clean_vendor}_{date_str}_{counter}.json"
            filepath = receipts_dir / filename
            counter += 1
        
        # Receipt data
        receipt_data = {
            "receiptNumber": receipt_number,
            "type": "PURCHASE",
            "vendor": context.vendor,
            "date": context.date[:10] if context.date else datetime.now().strftime('%Y-%m-%d'),
            "amount": round(context.amount, 2),
            "card": f"****{context.card}" if context.card != '0000' else "****",
            "description": context.description if context.description else None,
            "metadata": {
                "extractionMethod": "LLM",
                "generated": datetime.now().isoformat() + "Z",
                "originalEmail": context.subject if context.subject else "Unknown",
                "emailId": context.email_id
            }
        }
        
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(receipt_data, f, indent=2, ensure_ascii=False)
        
        context.receipt_path = str(filepath)
        logger.info(f"✅ Generated receipt: {filename} (${context.amount:.2f}) - #: {receipt_number}")
        context.mark_read()
        return True


# ============================================================================
# Main Processor
# ============================================================================

class TransactionProcessor:
    """Process email transactions - only FINANCE_TRANSACTION generates receipts."""
    
    def __init__(self, gmail_agent, settings, llm_client):
        self.gmail_agent = gmail_agent
        self.settings = settings
        self.llm_client = llm_client
    
    def process_item(self, item: Dict) -> Optional[Dict]:
        context = TransactionContext(item, self.gmail_agent, self.settings, self.llm_client)
        
        logger.info(f"📊 Processing: category={context.category}, action={context.action}")
        
        # Only FINANCE_TRANSACTION with generate and amount > 0
        if context.category == "FINANCE_TRANSACTION" and context.action == "generate":
            amount = item.get("amount", 0)
            if amount > 0:
                handler = CategoryValidationHandler()
                handler.handle(context)
                if context.receipt_path:
                    return {
                        "vendor": context.vendor,
                        "amount": context.amount,
                        "path": context.receipt_path,
                        "bank": "GEN",
                        "type": "PURCHASE"
                    }
        
        # Everything else: mark as read
        if context.email_id and context.email_id != "unknown":
            mark_email_read(self.gmail_agent.service, context.email_id)
            logger.info(f"📧 Marked email {context.email_id[:10]}... as read")
        else:
            logger.info(f"⏭️ Skipping: {context.category} → READ (no expense)")
        
        return None


# ============================================================================
# Node Factory
# ============================================================================

def create_generate_node(settings, gmail_agent, llm_client):
    """Create node that generates receipts only for FINANCE_TRANSACTION."""
    
    def generate_receipts(state: GmailState) -> Dict:
        logger.info("gmail.generate › generating receipts from bank transactions")
        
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