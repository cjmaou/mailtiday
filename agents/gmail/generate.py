# ai_agent/agents/gmail/generate.py

"""Generate receipt files from bank transaction emails."""
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Dict
import csv

from .state import GmailState
from .helpers import get_header, get_email_body, extract_amount_from_text, mark_email_read
from ..bank_registry import get_bank_handler

logger = logging.getLogger(__name__)


def create_generate_node(settings, gmail_agent, llm_client):
    """Create node that generates receipts from bank transactions."""
    
    receipts_dir = Path(settings.receipts_dir)
    receipts_dir.mkdir(parents=True, exist_ok=True)
    
    def check_duplicate_transaction(vendor: str, amount: float, date: str, card_last4: str, email_id: str = "") -> bool:
        """Check if transaction already exists in expenses CSV to prevent duplicates."""
        expenses_file = Path(settings.expenses_dir) / f"expenses_{datetime.now().strftime('%Y_%m')}.csv"
        
        if not expenses_file.exists():
            return False
        
        try:
            with open(expenses_file, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    # Check for matching transaction within same day
                    if (row.get('amount') == str(amount) and 
                        row.get('vendor', '').lower() == vendor.lower() and
                        row.get('card_last4') == card_last4 and
                        row.get('date') == date):
                        logger.warning(f"🔄 DUPLICATE DETECTED: {vendor} ${amount} on {date} (Card: ****{card_last4}) - Email: {email_id[:10]}...")
                        logger.warning(f"   Original receipt: {row.get('receipt_file', 'unknown')}")
                        return True
        except Exception as e:
            logger.warning(f"Error checking duplicates: {e}")
        
        return False
    
    def generate_receipts(state: GmailState) -> Dict:
        logger.info("gmail.generate › generating receipts from bank transactions")
        generated = []
        paths = list(state.get("receipt_paths", []))
        
        for item in state.get("classified", []):
            if item.get("action") != "generate":
                continue
            
            msg = item.get("msg", {})
            email_id = msg.get("id", "unknown")
            sender = get_header(msg, "From")
            subject = get_header(msg, "Subject")
            body = get_email_body(msg, 4000)
            
            # Try bank handler
            bank_handler = get_bank_handler(sender, subject, body)
            if bank_handler:
                extracted = bank_handler.llm_extract(sender, subject, body, llm_client)
                if not extracted:
                    extracted = bank_handler.extract_transaction(sender, subject, body)
                logger.info(f"Using {bank_handler.bank_name} handler")
                bank_code = bank_handler.get_bank_code()
            else:
                extracted = {
                    "vendor": item.get("vendor", "Unknown"),
                    "amount": item.get("amount", 0),
                    "date": item.get("date", datetime.now().strftime("%Y-%m-%d")),
                    "card_last4": item.get("card_last4", "0000")
                }
                bank_code = "BANK"
            
            vendor = extracted.get("vendor", "Unknown")
            amount = extracted.get("amount", item.get("amount", 0))
            date = extracted.get("date", item.get("date", datetime.now().strftime("%Y-%m-%d")))
            card = extracted.get("card_last4", item.get("card_last4", "0000"))
            
            if amount <= 0:
                amount = extract_amount_from_text(body)
                if amount <= 0:
                    logger.warning(f"No amount found - skipping email {email_id[:10]}...")
                    mark_email_read(gmail_agent.service, email_id)
                    continue
            
            # Check for duplicate before generating
            if check_duplicate_transaction(vendor, amount, date, card, email_id):
                logger.info(f"⏭️ Skipping duplicate - marking email {email_id[:10]}... as read")
                mark_email_read(gmail_agent.service, email_id)
                continue
            
            # Create filename
            clean_vendor = re.sub(r'[^A-Za-z0-9]', '_', vendor)[:30]
            clean_vendor = re.sub(r'_+', '_', clean_vendor).strip('_')
            
            try:
                date_obj = datetime.strptime(date[:10], '%Y-%m-%d')
                date_str = date_obj.strftime('%Y%m%d')
            except (ValueError, TypeError):
                date_str = datetime.now().strftime('%Y%m%d')
            
            # Generate unique receipt number
            receipt_number = f"{bank_code}{date_str}-{card}-{int(amount * 100):03d}"
            
            filename = f"{bank_code}-{clean_vendor}_{date_str}.txt"
            filename = re.sub(r'_{2,}', '_', filename)
            filepath = receipts_dir / filename
            
            counter = 1
            while filepath.exists():
                filename = f"{bank_code}-{clean_vendor}_{date_str}_{counter}.txt"
                filepath = receipts_dir / filename
                counter += 1
            
            content = f"""BANK TRANSACTION RECEIPT
{'=' * 60}
Receipt #: {receipt_number}
Bank: {bank_code}
Vendor: {vendor}
Date: {date}
Amount: ${amount:.2f}
Card: ****{card if card != '0000' else '****'}
Handler: {bank_handler.bank_name if bank_handler else 'Fallback'}
Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

Transaction: Purchase of ${amount:.2f} at {vendor}
{'=' * 60}
"""
            filepath.write_text(content)
            generated.append({"vendor": vendor, "amount": amount, "path": str(filepath), "bank": bank_code})
            paths.append(str(filepath))
            logger.info(f"✅ Generated: {filename} (${amount:.2f}) - Receipt #: {receipt_number}")
            
            # Mark email as read after successful generation
            if mark_email_read(gmail_agent.service, email_id):
                logger.info(f"📧 Marked email {email_id[:10]}... as read")
            else:
                logger.error(f"❌ Failed to mark email {email_id[:10]}... as read")
        
        return {"generated_receipts": generated, "receipt_paths": paths}
    
    return generate_receipts