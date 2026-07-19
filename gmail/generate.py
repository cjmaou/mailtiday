# gmail/generate.py - Forcing deep LLM extraction with fallback protections

import logging
import re
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional, List, Any

from .state import GmailState
from .helpers import (
    get_header, get_email_body,
    extract_transaction_with_llm,
    mark_email_read, extract_amount_from_text
)
from gmail.category_config import get_category_config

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
        config = get_category_config()
        category = context.category
        action = context.action
        amount = context.item.get("amount", 0)
        
        if category == "FINANCE_TRANSACTION" and action == "generate" and amount > 0:
            purchase_categories = config.get_purchase_categories()
            if category in purchase_categories:
                logger.info(f"✅ Valid purchase: {category} amount=${amount}")
                return self._process_purchase(context)
        
        context.mark_skip(f"Category: {category}, action: {action} → READ (no expense)")
        context.mark_read()
        return False
    
    def _process_purchase(self, context: TransactionContext) -> bool:
        # 0. Initialize target variables cleanly to prevent loop cross-leakage
        context.card = "0000"
        
        msg = context.item.get("msg", {})
        context.email_id = context.item.get("id", "") or msg.get("id", "unknown")
        context.sender = get_header(msg, "From")
        context.subject = get_header(msg, "Subject")
        context.body = get_email_body(msg, 4000)
        
        context.date = context.item.get("date", "")
        context.description = context.item.get("description", "")

        # 🔮 FORCE FULL LLM EXTRACTION PIPELINE ON THE RAW EMAIL
        logger.info(f"🔮 Forcing deep LLM extraction for email {context.email_id} (bypassing generation pattern rules)...")
        extracted = extract_transaction_with_llm(
            context.sender, context.subject, context.body, context.llm_client
        )
        
        # 1. Capture base items cleanly from the fresh LLM generation pass
        raw_vendor = extracted.get("vendor", "").strip()
        raw_amount = extracted.get("amount", 0)
        raw_card = extracted.get("card_last4", "0000")
        
        if extracted.get("date"):
            context.date = extracted.get("date")
        if extracted.get("description"):
            context.description = extracted.get("description")

        # 🩹 Fallback safety: If LLM fails to isolate a vendor name, fall back to the initial item parsing
        if not raw_vendor:
            raw_vendor = context.item.get("vendor", "Unknown")

        # 🎯 Print out fresh LLM context payload for tracking and visibility
        logger.info(
            f"🧠 Grounded LLM Extraction Payload [Email ID: {context.email_id}]:\n"
            f"   - Vendor: '{raw_vendor}'\n"
            f"   - Amount: {raw_amount}\n"
            f"   - Card Last 4: '{raw_card}'\n"
            f"   - Date Found: '{context.date}'"
        )

        # 2. Strict Cross-Email Card Protection & Validation
        clean_card = re.sub(r'\D', '', str(raw_card))
        
        # 🛡️ DEFENSIVE GUARDRAIL: Strict Sender Domain matching for verified bank streams
        is_bank_sender = bool(re.search(r'@([^@\s]*\b(rbc|royalbank)\b)', context.sender.lower()))
        has_banking_context = any(kw in context.body.lower() for kw in ["credit card", "bank account", "transaction alert", "royal bank"])
        is_bank_alert = is_bank_sender and has_banking_context
        
        card_is_valid = False
        
        # If it is a verified bank alert email, validate or extract the card number
        if is_bank_alert:
            if len(clean_card) == 4 and clean_card != "0000":
                if clean_card in context.body:
                    context.card = clean_card
                    card_is_valid = True
                    logger.info(f"🔎 card_last4 matched '{clean_card}' on bank email {context.email_id} via text verification.")
            
            if not card_is_valid:
                card_match = re.search(r'\b(?:visa|mastercard|mc|amex|card|ending\s+in)\b[^0-9\n]*\b([0-9]{4})\b', context.body, re.IGNORECASE)
                if card_match:
                    context.card = card_match.group(1)
                    card_is_valid = True
                    logger.info(f"🔎 card_last4 regex fallback extracted '{context.card}' from bank email {context.email_id}")

        # 🛡️ MERCHANT INVOICE SANITIZATION RULES
        if not card_is_valid:
            if not is_bank_alert:
                merchant_card_match = re.search(r'\b(?:visa|mastercard|mc|amex|card|ending\s+in)\b[^0-9\n]*\b([0-9]{4})\b', context.body, re.IGNORECASE)
                if merchant_card_match:
                    context.card = merchant_card_match.group(1)
                    logger.info(f"🔎 card_last4 matched '{context.card}' on merchant email {context.email_id} via strict text matching.")
                else:
                    context.card = "0000"
            else:
                context.card = "0000"

        # 3. Strict Amount Validation & Normalization
        try:
            context.amount = float(raw_amount)
        except (ValueError, TypeError):
            context.amount = 0.0

        body_amounts = [float(a) for a in re.findall(r'\b\d+\.\d{2}\b', context.body)]
        if context.amount <= 0 or (context.amount not in body_amounts and f"{context.amount:.2f}" not in context.body):
            context.amount = extract_amount_from_text(context.body)

        # 4. Handle Vendor Assignments
        context.vendor = raw_vendor if raw_vendor else "Unknown"

        # 5. 🛡️ BANK vs MERCHANT DEDUPLICATION GUARDRAIL
        receipts_dir = Path(context.settings.receipts_dir)
        try:
            date_str = datetime.strptime(context.date[:10], '%Y-%m-%d').strftime('%Y%m%d')
        except:
            date_str = datetime.now().strftime('%Y%m%d')

        if receipts_dir.exists():
            for existing_file in receipts_dir.glob(f"GEN-*_{date_str}*.json"):
                try:
                    with open(existing_file, 'r', encoding='utf-8') as ef:
                        existing_data = json.load(ef)
                        if abs(existing_data.get("amount", 0.0) - context.amount) < 0.01:
                            logger.info(f"⏭️ Skipping duplicate alert: ${context.amount:.2f} already captured via {existing_file.name}")
                            context.mark_read()
                            
                            from .processed_tracker import get_processed_tracker
                            get_processed_tracker().mark_processed(context.email_id)
                            return False
                except Exception as e:
                    logger.debug(f"Error checking deduplication file {existing_file}: {e}")

        # 6. Final Validation Block
        if context.amount <= 0:
            context.mark_skip("Validation failed: No valid transaction amount discovered.")
            context.mark_read()
            return False

        return self._generate_receipt(context)

    def _generate_receipt(self, context: TransactionContext) -> bool:
        if context.amount <= 0:
            context.mark_skip(f"No amount found (amount={context.amount})")
            context.mark_read()
            return False
        
        receipts_dir = Path(context.settings.receipts_dir)
        receipts_dir.mkdir(parents=True, exist_ok=True)
        
        clean_vendor = re.sub(r'[^A-Za-z0-9]', '_', str(context.vendor))[:30]
        clean_vendor = re.sub(r'_+', '_', clean_vendor).strip('_') or "Unknown"
        
        try:
            date_obj = datetime.strptime(context.date[:10], '%Y-%m-%d')
            date_str = date_obj.strftime('%Y%m%d')
        except (ValueError, TypeError):
            date_str = datetime.now().strftime('%Y%m%d')
        
        card_suffix = context.card if context.card != '0000' else '****'
        receipt_number = f"GEN{date_str}-{card_suffix}-{int(context.amount * 100):03d}"
        
        filename = f"GEN-{clean_vendor}_{date_str}.json"
        filename = re.sub(r'_{2,}', '_', filename)
        filepath = receipts_dir / filename
        
        counter = 1
        while filepath.exists():
            filename = f"GEN-{clean_vendor}_{date_str}_{counter}.json"
            filepath = receipts_dir / filename
            counter += 1
        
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
        
        from .processed_tracker import get_processed_tracker
        tracker = get_processed_tracker()
        tracker.mark_processed(context.email_id)
        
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