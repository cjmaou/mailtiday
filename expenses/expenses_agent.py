# ai_agent/expenses/expenses_agent.py - Prevent duplicates before saving

import csv
import hashlib
import json
import logging
import re
import shutil
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Set

logger = logging.getLogger(__name__)

CSV_FIELDS = [
    'receipt_number', 'date', 'vendor', 'subtotal', 'tax', 'tip', 'total',
    'currency', 'category', 'payment_method', 'card_last4', 'source',
    'status', 'duplicate_of', 'confidence', 'manually_reviewed',
    'receipt_file', 'processed_date', 'notes',
]

VALID_CATEGORIES = {'food', 'grocery', 'transport', 'shopping',
                    'entertainment', 'utilities', 'health', 'travel',
                    'subscription', 'service', 'other'}
VALID_PAYMENT = {'credit', 'debit', 'cash', 'unknown'}
DEFAULT_CURRENCY = 'CAD'


def _monthly_csv_name(date_str: str) -> str:
    try:
        dt = datetime.strptime(date_str[:10], '%Y-%m-%d')
    except (ValueError, TypeError):
        dt = datetime.now()
    return f"expenses_{dt.strftime('%Y_%m')}.csv"


def _make_receipt_number(vendor: str, date_str: str, card_last4: str = '0000') -> str:
    import random
    abbrev = re.sub(r'[^A-Z]', '', vendor.upper())[:4] or 'UNKN'
    try:
        d = datetime.strptime(date_str[:10], '%Y-%m-%d').strftime('%Y%m%d')
    except (ValueError, TypeError):
        d = datetime.now().strftime('%Y%m%d')
    last4 = re.sub(r'\D', '', str(card_last4))[-4:].zfill(4)
    suffix = f"{random.randint(0, 999):03d}"
    return f"{abbrev}{d}-{last4}-{suffix}"


def _confidence(data: dict) -> str:
    score = 0
    if data.get('vendor') and data['vendor'] not in ('Unknown', ''):
        score += 1
    if float(data.get('total', 0)) > 0:
        score += 1
    if data.get('date') and data['date'] not in ('', '1970-01-01'):
        score += 1
    if float(data.get('subtotal', 0)) > 0:
        score += 1
    return 'high' if score >= 4 else ('medium' if score >= 2 else 'low')


def _remove_special_chars(text: str) -> str:
    if not text:
        return ''
    text = unicodedata.normalize('NFKD', text).encode('ASCII', 'ignore').decode('ASCII')
    text = re.sub(r'[^\w\s\-\.]', ' ', text)
    return re.sub(r'\s+', ' ', text).strip()


VENDOR_MAP = {
    'TIM HORTONS': 'Tim Hortons', 'TIMHORTONS': 'Tim Hortons',
    'STARBUCKS': 'Starbucks', 'WALMART': 'Walmart',
    'COSTCO': 'Costco', 'TARGET': 'Target',
    'SAFEWAY': 'Safeway', 'LOBLAWS': 'Loblaws',
    'SOBEYS': 'Sobeys', 'MCDONALDS': "McDonald's",
    'TOPS': 'Tops Supermarket',
    'T AND T': 'T&T Supermarket', 'T&T': 'T&T Supermarket',
    'HOME DEPOT': 'Home Depot',
    'RBC': 'RBC Royal Bank',
    'CO-OP': 'Co-op',
    'COOP': 'Co-op',
}

_STRIP_PATTERNS = [
    r'\b\d{3,}\b', r'\b[A-Z]{2}\b',
    r'\b(?:STORE|INC|LLC|LTD|CORP|CO)\b',
    r'\b(?:CALGARY|EDMONTON|VANCOUVER|TORONTO|OTTAWA|MONTREAL)\b',
    r'[#\d]+', r'\s+#\s*\d+', r'\,?\s*NO$',
]


def clean_vendor(vendor: str) -> str:
    if not vendor:
        return 'Unknown'
    v = _remove_special_chars(str(vendor))
    for pat in _STRIP_PATTERNS:
        v = re.sub(pat, '', v, flags=re.IGNORECASE)
    v = re.sub(r'\s+', ' ', v).strip()
    v = re.sub(r'^[^A-Za-z]+', '', v)
    v = re.sub(r'[^A-Za-z]+$', '', v)
    if not v or len(v) < 2:
        return 'Unknown'
    vu = v.upper()
    for key, val in VENDOR_MAP.items():
        if key in vu:
            return val
    return v.title()


class ExpensesAgent:

    TEXT_EXTENSIONS = ['*.txt', '*.pdf']
    IMAGE_EXTENSIONS = ['*.jpg', '*.jpeg', '*.png']
    JSON_EXTENSIONS = ['*.json']  # Support JSON receipts

    def __init__(self, settings, llm_client):
        self.settings = settings
        self.llm_client = llm_client

        self.receipts_dir = Path(settings.receipts_dir)
        self.expenses_dir = Path(settings.expenses_dir)
        self.processed_dir = self.receipts_dir / 'processed'
        self.failed_dir = self.receipts_dir / 'failed'

        for d in (self.receipts_dir, self.expenses_dir,
                  self.processed_dir, self.failed_dir):
            d.mkdir(parents=True, exist_ok=True)

        logger.info(f"ExpensesAgent ready — receipts: {self.receipts_dir}, expenses: {self.expenses_dir}")

    # ==================================================================
    # Duplicate detection BEFORE saving
    # ==================================================================

    def _is_duplicate(self, vendor: str, total: float, date: str, csv_path: Path) -> Tuple[bool, str]:
        """Check if transaction already exists in CSV (BEFORE saving)"""
        if not csv_path.exists():
            return False, ""
        
        vendor_clean = clean_vendor(vendor).lower()
        total_rounded = round(total, 2)
        date_str = date[:10]
        
        try:
            with open(csv_path, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    # Only check successful transactions (not duplicates)
                    if row.get('status') != 'success':
                        continue
                    
                    existing_vendor = clean_vendor(row.get('vendor', '')).lower()
                    try:
                        existing_total = round(float(row.get('total', 0)), 2)
                    except (ValueError, TypeError):
                        continue
                    existing_date = row.get('date', '')[:10]
                    
                    # Exact match: same vendor + amount + date
                    if (existing_vendor == vendor_clean and
                        abs(existing_total - total_rounded) < 0.05 and
                        existing_date == date_str):
                        logger.info(f"Duplicate found: {vendor_clean} - ${total_rounded:.2f} on {date_str}")
                        return True, row.get('receipt_number', 'unknown')

                    # Near-date match: same vendor + amount within 3 days
                    try:
                        d1 = datetime.strptime(existing_date, '%Y-%m-%d')
                        d2 = datetime.strptime(date_str, '%Y-%m-%d')
                        if (existing_vendor == vendor_clean and
                                abs(existing_total - total_rounded) < 0.05 and
                                abs((d1 - d2).days) <= 3):
                            logger.info(f"Duplicate found (within 3 days): {vendor_clean} - ${total_rounded:.2f} on {date_str}")
                            return True, row.get('receipt_number', 'unknown')
                    except ValueError:
                        pass
        except Exception as e:
            logger.error(f"Error checking duplicate: {e}")
        
        return False, ""

    # ==================================================================
    # JSON receipt fast path
    # ==================================================================

    def _extract_from_json(self, file_path: Path) -> Optional[Dict[str, Any]]:
        """
        Extract receipt info from JSON file (fast path - no LLM call).
        Expects the JSON schema from generate.py.
        """
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            # Map JSON fields to expenses_agent format
            vendor = clean_vendor(str(data.get('vendor', 'Unknown')))
            total = float(data.get('amount', 0))
            date_val = str(data.get('date', '')).strip()
            if not date_val or date_val.lower() == 'null':
                date_val = datetime.now().strftime('%Y-%m-%d')
            date_val = date_val[:10]
            
            # Extract card_last4 from card field (format: "****0698")
            card = data.get('card', '****0000')
            card_last4 = re.sub(r'\D', '', card)[-4:].zfill(4) if card else '0000'
            
            # Determine category
            category = 'other'
            if any(word in vendor.lower() for word in ['grocery', 'market', 'supermarket', 'co-op', 'save', 'food']):
                category = 'grocery'
            elif any(word in vendor.lower() for word in ['restaurant', 'cafe', 'coffee', 'tim', 'starbucks', 'mcdonald']):
                category = 'food'
            elif any(word in vendor.lower() for word in ['uber', 'taxi', 'transit', 'gas']):
                category = 'transport'
            elif any(word in vendor.lower() for word in ['walmart', 'target', 'costco', 'home depot']):
                category = 'shopping'
            
            receipt_number = data.get('receiptNumber', _make_receipt_number(vendor, date_val, card_last4))
            conf = 'high' if total > 0 and vendor != 'Unknown' else 'medium'
            
            return {
                'receipt_number': receipt_number,
                'date': date_val,
                'vendor': vendor,
                'subtotal': round(total, 2),
                'tax': 0.0,
                'tip': 0.0,
                'total': round(total, 2),
                'currency': 'CAD',
                'category': category,
                'payment_method': 'credit',
                'card_last4': card_last4,
                'source': data.get('metadata', {}).get('extractionMethod', 'json_receipt'),
                'status': 'success',
                'duplicate_of': '',
                'confidence': conf,
                'manually_reviewed': 'false',
                'receipt_file': file_path.name,
                'processed_date': datetime.now().isoformat(),
                'notes': f"JSON receipt from {data.get('metadata', {}).get('originalEmail', 'email')}",
            }
        except json.JSONDecodeError as e:
            logger.error(f"Invalid JSON in {file_path.name}: {e}")
            return None
        except Exception as e:
            logger.error(f"Error extracting from JSON {file_path.name}: {e}")
            return None

    # ==================================================================
    # Public API - ONLY save if NOT duplicate
    # ==================================================================

    def process_receipts(self, source: str = 'vendor_receipt') -> Dict[str, Any]:
        """Process receipts - ONLY save if NOT a duplicate"""
        logger.info("=" * 40)
        logger.info("PROCESS_RECEIPTS CALLED")
        logger.info("=" * 40)

        receipts = self._get_receipt_files()
        if not receipts:
            return {
                "status": "no_receipts", "message": "No new receipts found",
                "successful": 0, "failed": 0, "duplicates": 0, "total_amount": 0.0,
            }

        logger.info(f"Processing {len(receipts)} receipt(s)")
        successful, failed, duplicates = [], [], []

        for receipt in receipts:
            try:
                logger.info(f"--- {receipt.name} ---")
                
                # FAST PATH: Try JSON extraction first (no LLM call)
                extracted = None
                if receipt.suffix.lower() == '.json':
                    extracted = self._extract_from_json(receipt)
                    if extracted:
                        logger.info(f"✅ JSON fast path: extracted {extracted.get('vendor')} - ${extracted.get('total'):.2f}")
                
                # FALLBACK: Use LLM extraction for TXT/PDF or if JSON failed
                if not extracted:
                    extracted = self._extract_with_llm(receipt, source)

                if not extracted or extracted.get('total', 0) <= 0:
                    failed.append({"file": receipt.name, "error": "Could not extract total"})
                    self._move(receipt, success=False)
                    continue

                vendor = extracted.get('vendor', 'Unknown')
                total = extracted.get('total', 0)
                date = extracted.get('date', datetime.now().strftime("%Y-%m-%d"))
                
                csv_path = self._get_monthly_csv(date, create=False)
                
                # Check for duplicate BEFORE saving
                is_dup, dup_ref = self._is_duplicate(vendor, total, date, csv_path)

                if is_dup:
                    duplicates.append({
                        "file": receipt.name,
                        "vendor": vendor,
                        "total": total,
                        "duplicate_of": dup_ref
                    })
                    self._move(receipt, success=True)
                    logger.info(f"⏭️ SKIPPED duplicate: {vendor} - ${total:.2f} (already exists as {dup_ref})")
                    continue

                csv_path = self._get_monthly_csv(date, create=True)
                extracted['status'] = 'success'
                self._save_to_csv(extracted, csv_path)
                self._move(receipt, success=True)

                successful.append(extracted)
                logger.info(f"✅ SAVED new: {vendor} - ${total:.2f} (receipt: {extracted['receipt_number']})")

            except Exception as e:
                logger.error(f"Error processing {receipt.name}: {e}", exc_info=True)
                failed.append({"file": receipt.name, "error": str(e)})
                self._move(receipt, success=False)

        return {
            "status": "success",
            "successful": len(successful),
            "failed": len(failed),
            "duplicates": len(duplicates),
            "total_amount": sum(e.get('total', 0) for e in successful),
            "receipt_numbers": [s['receipt_number'] for s in successful],
            "message": (
                f"Added {len(successful)} new expenses, "
                f"Skipped {len(duplicates)} duplicates, "
                f"Failed {len(failed)}"
            ),
        }

    def get_expense_summary(self) -> Dict[str, Any]:
        """Simple summary - ONLY counts successful transactions (no duplicates)"""
        import pandas as pd
        
        all_transactions = []
        csv_files = sorted(self.expenses_dir.glob('expenses_*.csv'))
        
        if not csv_files:
            return {"status": "no_data", "message": "No expense files found"}
        
        for csv_path in csv_files:
            try:
                with open(csv_path, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        if row.get('status') == 'success':
                            try:
                                total = float(row.get('total', 0))
                                if total > 0:
                                    all_transactions.append({
                                        'date': row.get('date', '')[:10],
                                        'vendor': row.get('vendor', 'Unknown'),
                                        'total': total,
                                        'category': row.get('category', 'other'),
                                    })
                            except (ValueError, TypeError):
                                continue
            except Exception as e:
                logger.error(f"Error reading {csv_path}: {e}")
        
        if not all_transactions:
            return {"status": "no_data", "message": "No successful expenses found"}
        
        df = pd.DataFrame(all_transactions)
        df['total'] = pd.to_numeric(df['total'])
        
        total_expenses = df['total'].sum()
        transaction_count = len(df)
        average_expense = total_expenses / transaction_count if transaction_count > 0 else 0
        
        by_category = df.groupby('category')['total'].sum().to_dict()
        by_category = dict(sorted(by_category.items(), key=lambda x: -x[1]))
        
        by_vendor = df.groupby('vendor')['total'].sum().to_dict()
        by_vendor = dict(sorted(by_vendor.items(), key=lambda x: -x[1])[:10])
        
        logger.info(f"Summary: {transaction_count} transactions, total ${total_expenses:.2f}")
        
        return {
            "status": "success",
            "total_expenses": round(total_expenses, 2),
            "average_expense": round(average_expense, 2),
            "transaction_count": transaction_count,
            "by_category": by_category,
            "by_vendor": by_vendor,
        }

    # ==================================================================
    # Helper methods
    # ==================================================================

    def _get_receipt_files(self) -> List[Path]:
        """Get all unprocessed receipt files from the receipts directory."""
        # Get all extensions
        extensions = self.TEXT_EXTENSIONS + self.JSON_EXTENSIONS
        all_files = []
        for ext in extensions:
            all_files.extend(self.receipts_dir.glob(ext))
        
        # Exclude files already in processed or failed directories
        done = set()
        for d in (self.processed_dir, self.failed_dir):
            if d.exists():
                done.update(f.name for f in d.glob('*'))
        
        return [f for f in all_files if f.name not in done]

    def _extract_with_llm(self, receipt_path: Path, source: str = 'vendor_receipt') -> Optional[Dict[str, Any]]:
        content = self._read_file_content(receipt_path)
        if not content or not content.strip():
            content = f"Receipt file: {receipt_path.stem}"
        content = content[:2000]

        prompt = f"""Extract receipt information. Return ONLY JSON.

Receipt:
{content}

Return: {{"vendor": "store name", "total": 0.00, "tax": 0.00, "category": "food/grocery/shopping/service/other", "date": "YYYY-MM-DD", "subtotal": 0.00, "tip": 0.00, "currency": "CAD", "payment_method": "credit", "card_last4": "0000"}}
"""
        try:
            response = self.llm_client.generate(prompt)
            data = self._parse_json(response)
        except Exception as e:
            logger.error(f"LLM failed: {e}")
            data = {}

        for field in ('subtotal', 'tax', 'tip', 'total'):
            try:
                data[field] = float(data.get(field) or 0)
            except:
                data[field] = 0.0

        if data.get('total', 0) <= 0:
            data['total'] = self._scan_total(content)
            if data['total'] > 0 and data.get('subtotal', 0) == 0:
                data['subtotal'] = round(data['total'] - data['tax'] - data['tip'], 2)

        if data.get('total', 0) <= 0:
            return None

        vendor = clean_vendor(str(data.get('vendor') or receipt_path.stem))
        date_val = str(data.get('date') or '').strip()
        if not date_val or date_val.lower() == 'null':
            date_val = datetime.now().strftime('%Y-%m-%d')
        date_val = date_val[:10]

        category = data.get('category', 'other')
        if category not in VALID_CATEGORIES:
            category = 'other'
        payment = data.get('payment_method', 'unknown')
        if payment not in VALID_PAYMENT:
            payment = 'unknown'
        currency = str(data.get('currency') or DEFAULT_CURRENCY).upper()
        card = re.sub(r'\D', '', str(data.get('card_last4') or ''))[-4:].zfill(4)

        conf = _confidence(data)
        rn = _make_receipt_number(vendor, date_val, card)

        return {
            'receipt_number': rn,
            'date': date_val,
            'vendor': vendor,
            'subtotal': round(data['subtotal'], 2),
            'tax': round(data['tax'], 2),
            'tip': round(data['tip'], 2),
            'total': round(data['total'], 2),
            'currency': currency,
            'category': category,
            'payment_method': payment,
            'card_last4': card,
            'source': source,
            'status': 'success',
            'duplicate_of': '',
            'confidence': conf,
            'manually_reviewed': 'false',
            'receipt_file': receipt_path.name,
            'processed_date': datetime.now().isoformat(),
            'notes': f"Auto-processed",
        }

    def _parse_json(self, text: str) -> dict:
        import json
        clean = re.sub(r'```(?:json)?|```', '', text).strip()
        try:
            return json.loads(clean)
        except:
            m = re.search(r'\{.*\}', clean, re.DOTALL)
            if m:
                try:
                    return json.loads(m.group())
                except:
                    pass
        return {}

    def _scan_total(self, content: str) -> float:
        patterns = [
            r'TOTAL\s*[:\$]\s*(\d+\.\d{2})',
            r'Total\s+Due\s*[:\$]\s*(\d+\.\d{2})',
            r'Amount\s+Due\s*[:\$]\s*(\d+\.\d{2})',
            r'Grand\s+Total\s*[:\$]\s*(\d+\.\d{2})',
            r'Total\s*[:\$]\s*(\d+\.\d{2})',
        ]
        for pat in patterns:
            m = re.search(pat, content, re.IGNORECASE)
            if m:
                return float(m.group(1))
        return 0.0

    def _read_file_content(self, file_path: Path) -> str:
        try:
            suffix = file_path.suffix.lower()
            if suffix == '.txt':
                with open(file_path, encoding='utf-8') as f:
                    return f.read()
            elif suffix == '.pdf':
                try:
                    import PyPDF2
                    text = ''
                    with open(file_path, 'rb') as f:
                        for page in PyPDF2.PdfReader(f).pages:
                            text += (page.extract_text() or '') + '\n'
                    return text
                except ImportError:
                    return ''
            return ''
        except Exception as e:
            logger.error(f"Read error: {e}")
            return ''

    def _get_monthly_csv(self, date_str: str, create: bool = True) -> Path:
        fname = _monthly_csv_name(date_str)
        csv_path = self.expenses_dir / fname
        if create and not csv_path.exists():
            with open(csv_path, 'w', newline='', encoding='utf-8') as f:
                csv.DictWriter(f, fieldnames=CSV_FIELDS).writeheader()
        return csv_path

    def _save_to_csv(self, data: Dict, csv_path: Path):
        if not csv_path.exists():
            with open(csv_path, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
                writer.writeheader()
            logger.info(f"Created new CSV file: {csv_path.name}")
        
        row = {field: data.get(field, '') for field in CSV_FIELDS}
        with open(csv_path, 'a', newline='', encoding='utf-8') as f:
            csv.DictWriter(f, fieldnames=CSV_FIELDS).writerow(row)
        logger.info(f"Saved {data.get('receipt_number')} to {csv_path.name}")

    def _move(self, receipt_path: Path, success: bool):
        dest = (self.processed_dir if success else self.failed_dir) / receipt_path.name
        try:
            shutil.move(str(receipt_path), str(dest))
        except Exception as e:
            logger.error(f"Move error: {e}")


__all__ = ['ExpensesAgent']