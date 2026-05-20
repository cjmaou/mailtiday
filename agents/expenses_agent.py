# ai_agent/agents/expenses_agent.py - Fixed duplicate detection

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

# ---------------------------------------------------------------------------
# CSV schema
# ---------------------------------------------------------------------------
CSV_FIELDS = [
    'receipt_number', 'date', 'vendor', 'subtotal', 'tax', 'tip', 'total',
    'currency', 'category', 'payment_method', 'card_last4', 'source',
    'status', 'duplicate_of', 'confidence', 'manually_reviewed',
    'receipt_file', 'processed_date', 'notes',
]

VALID_CATEGORIES = {'food', 'grocery', 'transport', 'shopping',
                    'entertainment', 'utilities', 'health', 'travel',
                    'subscription', 'other'}
VALID_PAYMENT = {'credit', 'debit', 'cash', 'unknown'}
DEFAULT_CURRENCY = 'CAD'


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Vendor cleaning
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------

class ExpensesAgent:

    TEXT_EXTENSIONS = ['*.txt', '*.pdf']
    IMAGE_EXTENSIONS = ['*.jpg', '*.jpeg', '*.png']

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
    # Load existing transactions from CSV (for duplicate detection)
    # ==================================================================

    def _load_existing_from_csv(self, csv_path: Path) -> Set[Tuple[str, float, str]]:
        """Load successful transactions from a specific CSV file"""
        transactions = set()
        if not csv_path.exists():
            return transactions
        
        try:
            with open(csv_path, encoding='utf-8', newline='') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    if row.get('status') == 'success':
                        try:
                            vendor = clean_vendor(row.get('vendor', '')).lower()
                            total = round(float(row.get('total', 0)), 2)
                            date = row.get('date', '')[:10]
                            if total > 0 and vendor and vendor != 'unknown':
                                transactions.add((vendor, total, date))
                        except (ValueError, TypeError):
                            continue
        except Exception as e:
            logger.error(f"Error reading {csv_path}: {e}")
        
        return transactions

    def _is_duplicate_in_csv(self, extracted: Dict, csv_path: Path) -> Tuple[bool, str]:
        """Check if transaction already exists in the target CSV file"""
        if not csv_path.exists():
            return False, ""
        
        new_vendor = clean_vendor(extracted.get('vendor', '')).lower()
        new_total = round(float(extracted.get('total', 0)), 2)
        new_date = extracted.get('date', '')[:10]
        
        try:
            with open(csv_path, encoding='utf-8', newline='') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    if row.get('status') != 'success':
                        continue
                    
                    existing_vendor = clean_vendor(row.get('vendor', '')).lower()
                    try:
                        existing_total = round(float(row.get('total', 0)), 2)
                    except (ValueError, TypeError):
                        continue
                    existing_date = row.get('date', '')[:10]
                    
                    # Check for exact match
                    if (existing_vendor == new_vendor and 
                        abs(existing_total - new_total) < 0.05 and 
                        existing_date == new_date):
                        logger.info(f"Duplicate found in CSV: {new_vendor} - ${new_total:.2f} on {new_date}")
                        return True, row.get('receipt_number', 'unknown')
                    
                    # Check for vendor similarity + amount match (different date)
                    vendor_match = (new_vendor == existing_vendor or
                                   new_vendor in existing_vendor or
                                   existing_vendor in new_vendor)
                    if vendor_match and abs(existing_total - new_total) < 0.05:
                        logger.info(f"Potential duplicate (vendor+amount): {new_vendor} - ${new_total:.2f}")
                        return True, row.get('receipt_number', 'unknown')
        except Exception as e:
            logger.error(f"Error checking duplicates in CSV: {e}")
        
        return False, ""

    # ==================================================================
    # Public API
    # ==================================================================

    def process_receipts(self, source: str = 'vendor_receipt') -> Dict[str, Any]:
        """Process receipts with duplicate detection against existing CSV"""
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
                extracted = self._extract_with_llm(receipt, source)

                if not extracted or extracted.get('total', 0) <= 0:
                    failed.append({"file": receipt.name, "error": "Could not extract total"})
                    self._move(receipt, success=False)
                    continue

                # Determine which monthly CSV this belongs to
                csv_path = self._get_monthly_csv(extracted['date'], create=False)
                
                # Check if this transaction already exists in the CSV
                is_duplicate, duplicate_ref = self._is_duplicate_in_csv(extracted, csv_path)

                if is_duplicate:
                    extracted['status'] = 'duplicate'
                    extracted['duplicate_of'] = duplicate_ref
                    duplicates.append({
                        "file": receipt.name,
                        "vendor": extracted.get('vendor'),
                        "total": extracted.get('total'),
                        "existing_receipt": duplicate_ref
                    })
                    logger.info(f"⏭️ {receipt.name} is DUPLICATE of {duplicate_ref}")
                    # Still save for record (as duplicate)
                    csv_path = self._get_monthly_csv(extracted['date'], create=True)
                    self._save_to_csv(extracted, csv_path)
                    self._move(receipt, success=True)
                    continue

                # New transaction - save it
                extracted['status'] = 'success'
                csv_path = self._get_monthly_csv(extracted['date'], create=True)
                self._save_to_csv(extracted, csv_path)
                self._move(receipt, success=True)

                successful.append(extracted)
                logger.info(f"✅ {receipt.name} → {extracted['receipt_number']} (${extracted['total']:.2f}) NEW")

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
                f"Processed {len(successful)} new, "
                f"{len(duplicates)} duplicates, "
                f"{len(failed)} failed"
            ),
        }

    def get_monthly_summary(self, year: int, month: int) -> Dict[str, Any]:
        fname = f"expenses_{year}_{month:02d}.csv"
        csv_path = self.expenses_dir / fname
        if not csv_path.exists():
            return {"status": "no_data", "message": f"No data for {year}-{month:02d}"}
        
        rows = self._read_csv(csv_path)
        ok = [r for r in rows if r.get('status') == 'success']

        def _f(v):
            try: return float(v)
            except: return 0.0

        totals = [_f(r.get('total')) for r in ok]
        by_cat = {}
        by_vendor = {}
        for r in ok:
            c = r.get('category', 'other')
            by_cat[c] = by_cat.get(c, 0) + _f(r.get('total'))
            v = r.get('vendor', 'Unknown')
            by_vendor[v] = by_vendor.get(v, 0) + _f(r.get('total'))

        return {
            "status": "success",
            "period": f"{year}-{month:02d}",
            "transaction_count": len(ok),
            "total_expenses": sum(totals),
            "average_expense": sum(totals) / len(totals) if totals else 0,
            "by_category": dict(sorted(by_cat.items(), key=lambda x: -x[1])),
            "by_vendor": dict(sorted(by_vendor.items(), key=lambda x: -x[1])[:10]),
            "duplicates_found": len([r for r in rows if r.get('status') == 'duplicate']),
            "needs_review": len([r for r in rows if r.get('status') == 'needs_review']),
        }

    def get_expense_summary(self) -> Dict[str, Any]:
        all_rows = []
        for p in sorted(self.expenses_dir.glob('expenses_*.csv')):
            all_rows.extend(self._read_csv(p))
        
        ok = [r for r in all_rows if r.get('status') == 'success']
        if not ok:
            return {"status": "no_data", "message": "No successful expenses found"}

        def _f(v):
            try: return float(v)
            except: return 0.0

        totals = [_f(r.get('total')) for r in ok]
        by_cat = {}
        for r in ok:
            c = r.get('category', 'other')
            by_cat[c] = by_cat.get(c, 0) + _f(r.get('total'))
        
        return {
            "status": "success",
            "total_expenses": sum(totals),
            "average_expense": sum(totals) / len(totals) if totals else 0,
            "transaction_count": len(ok),
            "by_category": by_cat,
        }

    # ==================================================================
    # LLM extraction (simplified)
    # ==================================================================

    def _extract_with_llm(self, receipt_path: Path, source: str = 'vendor_receipt') -> Optional[Dict[str, Any]]:
        content = self._read_file_content(receipt_path)
        if not content or not content.strip():
            content = f"Receipt file: {receipt_path.stem}"
        content = content[:2000]

        prompt = f"""Extract receipt information. Return ONLY JSON.

Receipt:
{content}

Return: {{"vendor": "store name", "total": 0.00, "tax": 0.00, "category": "food/grocery/shopping/other", "date": "YYYY-MM-DD", "subtotal": 0.00, "tip": 0.00, "currency": "CAD", "payment_method": "credit", "card_last4": "0000"}}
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

    # ==================================================================
    # File I/O
    # ==================================================================

    def _ocr_available(self) -> bool:
        try:
            import pytesseract
            from PIL import Image
            return True
        except ImportError:
            return False

    def _get_receipt_files(self) -> List[Path]:
        extensions = self.TEXT_EXTENSIONS[:]
        if self._ocr_available():
            extensions.extend(self.IMAGE_EXTENSIONS)
        all_files = [f for ext in extensions for f in self.receipts_dir.glob(ext)]
        done = {f.name for d in (self.processed_dir, self.failed_dir) if d.exists() for f in d.glob('*')}
        return [f for f in all_files if f.name not in done]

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
            elif suffix in ('.jpg', '.jpeg', '.png'):
                try:
                    import pytesseract
                    from PIL import Image
                    return pytesseract.image_to_string(Image.open(file_path))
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
        row = {field: data.get(field, '') for field in CSV_FIELDS}
        with open(csv_path, 'a', newline='', encoding='utf-8') as f:
            csv.DictWriter(f, fieldnames=CSV_FIELDS).writerow(row)

    def _read_csv(self, csv_path: Path) -> List[Dict]:
        with open(csv_path, encoding='utf-8', newline='') as f:
            return list(csv.DictReader(f))

    def _move(self, receipt_path: Path, success: bool):
        dest = (self.processed_dir if success else self.failed_dir) / receipt_path.name
        try:
            shutil.move(str(receipt_path), str(dest))
        except Exception as e:
            logger.error(f"Move error: {e}")


__all__ = ['ExpensesAgent']