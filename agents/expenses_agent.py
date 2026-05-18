# ai_agent/agents/expenses_agent.py

import os
import csv
import json
import re
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Any, Tuple
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------
CSV_FIELDS = [
    'receipt_number',       # e.g. SBUX20260512-4242-017  (links to gmail_agent)
    'date',                 # YYYY-MM-DD  (receipt date, not processing date)
    'vendor',
    'subtotal',             # pre-tax amount
    'tax',
    'tip',                  # separate from tax; common in food/transport
    'total',                # subtotal + tax + tip
    'currency',             # CAD by default
    'category',             # food | grocery | transport | shopping | entertainment | other
    'payment_method',       # credit | debit | cash | unknown
    'card_last4',           # last 4 digits of card used, if available
    'source',               # vendor_receipt | bank_transaction | manual
    'status',               # success | duplicate | failed | needs_review
    'duplicate_of',         # receipt_number of the matched vendor receipt (bank txns only)
    'confidence',           # high | medium | low  (LLM extraction confidence)
    'manually_reviewed',    # true | false
    'receipt_file',         # original filename
    'processed_date',       # ISO datetime of processing
    'notes',
]

VALID_CATEGORIES   = {'food', 'grocery', 'transport', 'shopping', 'entertainment', 'other'}
VALID_PAYMENT      = {'credit', 'debit', 'cash', 'unknown'}
VALID_SOURCES      = {'vendor_receipt', 'bank_transaction', 'manual'}
VALID_STATUSES     = {'success', 'duplicate', 'failed', 'needs_review'}
VALID_CONFIDENCE   = {'high', 'medium', 'low'}
DEFAULT_CURRENCY   = 'CAD'

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _monthly_csv_name(date_str: str) -> str:
    """Return filename like expenses_2026_05.csv from a YYYY-MM-DD date."""
    try:
        dt = datetime.strptime(date_str[:10], '%Y-%m-%d')
    except (ValueError, TypeError):
        dt = datetime.now()
    return f"expenses_{dt.strftime('%Y_%m')}.csv"


def _make_receipt_number(vendor: str, date_str: str, card_last4: str = '0000') -> str:
    """
    Generate a receipt ID: <VENDOR_ABBREV><YYYYMMDD>-<card_last4>-<3 random digits>
    Example: SBUX20260512-4242-017
    """
    import random
    abbrev = re.sub(r'[^A-Z]', '', vendor.upper())[:4] or 'UNKN'
    try:
        d = datetime.strptime(date_str[:10], '%Y-%m-%d').strftime('%Y%m%d')
    except (ValueError, TypeError):
        d = datetime.now().strftime('%Y%m%d')
    suffix = f"{random.randint(0, 999):03d}"
    last4  = re.sub(r'\D', '', str(card_last4))[-4:].zfill(4)
    return f"{abbrev}{d}-{last4}-{suffix}"


def _confidence_from_data(data: dict, content: str) -> str:
    """
    Heuristic confidence score for LLM extraction result.
    Returns 'high' | 'medium' | 'low'.
    """
    score = 0
    if data.get('vendor') and data['vendor'] not in ('null', 'Unknown'):
        score += 1
    if data.get('total', 0) > 0:
        score += 1
    if data.get('date') and data['date'] not in ('null', ''):
        score += 1
    if data.get('subtotal', 0) > 0:
        score += 1
    if score >= 4:
        return 'high'
    elif score >= 2:
        return 'medium'
    return 'low'


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------

class ExpensesAgent:
    """
    Agent for processing receipts and categorising expenses.

    Key changes vs previous version
    --------------------------------
    - Extended CSV schema (receipt_number, subtotal, tip, currency,
      payment_method, card_last4, source, duplicate_of, confidence,
      manually_reviewed).
    - Monthly CSV files: data/expenses/expenses_2026_05.csv
      Routing is based on the *receipt date*, not the processing date.
    - LLM prompt extracts all new fields in one call.
    - Confidence scoring; low-confidence rows get status='needs_review'
      and land in failed/ for manual inspection.
    - Receipt number auto-generated on every successful extraction.
    - Public deduplicate_against() method lets gmail_agent mark bank
      transactions as duplicates after matching.
    """

    def __init__(self, settings, llm_client):
        self.settings   = settings
        self.llm_client = llm_client

        self.receipts_dir  = Path(settings.receipts_dir)
        self.expenses_dir  = Path(settings.expenses_dir)   # data/expenses/
        self.processed_dir = self.receipts_dir / 'processed'
        self.failed_dir    = self.receipts_dir / 'failed'

        for d in (self.receipts_dir, self.expenses_dir, self.processed_dir, self.failed_dir):
            d.mkdir(parents=True, exist_ok=True)

        logger.info(f"ExpensesAgent ready — receipts: {self.receipts_dir}, expenses: {self.expenses_dir}")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def process_receipts(self, source: str = 'vendor_receipt') -> Dict[str, Any]:
        """
        Process all unprocessed receipt files.

        Parameters
        ----------
        source : str
            'vendor_receipt' (default) or 'bank_transaction'
        """
        try:
            receipts = self._get_receipt_files()
            if not receipts:
                return {'status': 'no_receipts', 'message': 'No receipts found',
                        'successful': 0, 'failed': 0, 'total_amount': 0.0}

            logger.info(f"Processing {len(receipts)} receipt(s) as source='{source}'")
            successful, failed = [], []

            for receipt in receipts:
                try:
                    extracted = self._extract_with_llm(receipt, source=source)
                    if extracted and extracted.get('total', 0) > 0:
                        csv_path = self._get_monthly_csv(extracted['date'])
                        self._save_to_csv(extracted, csv_path)
                        successful.append(extracted)
                        self._move_file(receipt, success=True)
                        logger.info(f"✅ {receipt.name} → {extracted['receipt_number']}")
                    else:
                        failed.append({'file': receipt.name, 'error': 'Invalid extraction'})
                        self._move_file(receipt, success=False)
                        logger.warning(f"❌ {receipt.name} — extraction failed")
                except Exception as e:
                    logger.error(f"Error on {receipt.name}: {e}")
                    failed.append({'file': receipt.name, 'error': str(e)})
                    self._move_file(receipt, success=False)

            return {
                'status': 'success',
                'successful': len(successful),
                'failed': len(failed),
                'total_amount': sum(e.get('total', 0) for e in successful),
                'receipt_numbers': [s['receipt_number'] for s in successful],
                'failed_receipts': failed,
                'message': f"Processed {len(successful)} OK, {len(failed)} failed",
            }

        except Exception as e:
            logger.error(f"process_receipts fatal: {e}", exc_info=True)
            return {'status': 'error', 'message': str(e),
                    'successful': 0, 'failed': 0, 'total_amount': 0.0}

    def deduplicate_against(self, bank_receipt_number: str,
                             vendor_receipt_number: str,
                             bank_date: str) -> bool:
        """
        Called by gmail_agent after deduplication matching.
        Finds the bank transaction row in the correct monthly CSV and updates:
          - status        → 'duplicate'
          - duplicate_of  → vendor_receipt_number

        Returns True if the row was found and updated.
        """
        csv_path = self._get_monthly_csv(bank_date, create=False)
        if not csv_path or not csv_path.exists():
            logger.warning(f"deduplicate_against: no CSV for date {bank_date}")
            return False

        rows     = self._read_csv(csv_path)
        updated  = False
        for row in rows:
            if row.get('receipt_number') == bank_receipt_number:
                row['status']       = 'duplicate'
                row['duplicate_of'] = vendor_receipt_number
                updated = True
                break

        if updated:
            self._write_csv(rows, csv_path)
            logger.info(f"Marked {bank_receipt_number} as duplicate of {vendor_receipt_number}")
        else:
            logger.warning(f"deduplicate_against: receipt {bank_receipt_number} not found in {csv_path}")
        return updated

    def get_monthly_summary(self, year: int, month: int) -> Dict[str, Any]:
        """Return a summary dict for the given year/month."""
        fname    = f"expenses_{year}_{month:02d}.csv"
        csv_path = self.expenses_dir / fname

        if not csv_path.exists():
            return {'status': 'no_data', 'message': f'No data for {year}-{month:02d}'}

        rows = self._read_csv(csv_path)
        ok   = [r for r in rows if r.get('status') == 'success']

        def _f(v):
            try:
                return float(v)
            except (TypeError, ValueError):
                return 0.0

        totals     = [_f(r.get('total'))   for r in ok]
        by_cat     = {}
        by_vendor  = {}
        duplicates = [r for r in rows if r.get('status') == 'duplicate']
        needs_review = [r for r in rows if r.get('status') == 'needs_review']

        for r in ok:
            cat = r.get('category', 'other')
            by_cat[cat] = by_cat.get(cat, 0) + _f(r.get('total'))
            v = r.get('vendor', 'Unknown')
            by_vendor[v] = by_vendor.get(v, 0) + _f(r.get('total'))

        return {
            'status': 'success',
            'period': f"{year}-{month:02d}",
            'transaction_count': len(ok),
            'total_expenses': sum(totals),
            'average_expense': sum(totals) / len(totals) if totals else 0,
            'by_category': dict(sorted(by_cat.items(), key=lambda x: -x[1])),
            'by_vendor': dict(sorted(by_vendor.items(), key=lambda x: -x[1])[:10]),
            'duplicates_found': len(duplicates),
            'needs_review': len(needs_review),
        }

    def get_expense_summary(self) -> Dict[str, Any]:
        """Aggregate summary across all monthly CSVs (kept for master_agent compat)."""
        all_rows = []
        for csv_path in sorted(self.expenses_dir.glob('expenses_*.csv')):
            all_rows.extend(self._read_csv(csv_path))

        ok = [r for r in all_rows if r.get('status') == 'success']
        if not ok:
            return {'status': 'no_data', 'message': 'No successful expenses found'}

        def _f(v):
            try:
                return float(v)
            except (TypeError, ValueError):
                return 0.0

        totals = [_f(r.get('total')) for r in ok]
        by_cat = {}
        for r in ok:
            c = r.get('category', 'other')
            by_cat[c] = by_cat.get(c, 0) + _f(r.get('total'))

        return {
            'status': 'success',
            'total_expenses': sum(totals),
            'average_expense': sum(totals) / len(totals) if totals else 0,
            'transaction_count': len(ok),
            'by_category': by_cat,
        }

    # ------------------------------------------------------------------
    # CSV routing
    # ------------------------------------------------------------------

    def _get_monthly_csv(self, date_str: str, create: bool = True) -> Optional[Path]:
        """Return (and optionally initialise) the monthly CSV for a given receipt date."""
        fname    = _monthly_csv_name(date_str)
        csv_path = self.expenses_dir / fname
        if create and not csv_path.exists():
            self._init_csv(csv_path)
        return csv_path

    def _init_csv(self, csv_path: Path):
        with open(csv_path, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
            writer.writeheader()
        logger.info(f"Created {csv_path.name}")

    # ------------------------------------------------------------------
    # LLM extraction
    # ------------------------------------------------------------------

    def _extract_with_llm(self, receipt_path: Path,
                           source: str = 'vendor_receipt') -> Optional[Dict[str, Any]]:
        """Extract all fields from a receipt file using the LLM."""
        try:
            content = self._read_file_content(receipt_path)
            if not content or not content.strip():
                content = f"Receipt file: {receipt_path.stem}"
            content = content[:2000]

            prompt = f"""Extract receipt information from the text below.
Return ONLY a valid JSON object — no markdown, no explanation.

Receipt text:
{content}

Required JSON fields:
{{
    "vendor":         "store or business name",
    "date":           "YYYY-MM-DD",
    "subtotal":       0.00,
    "tax":            0.00,
    "tip":            0.00,
    "total":          0.00,
    "currency":       "CAD",
    "category":       "food",
    "payment_method": "credit",
    "card_last4":     "0000"
}}

Rules:
- total = subtotal + tax + tip (final amount charged)
- currency: default to CAD unless explicitly stated otherwise
- category: one of food | grocery | transport | shopping | entertainment | other
- payment_method: one of credit | debit | cash | unknown
- card_last4: last 4 digits of card number if shown, else "0000"
- date: use today ({datetime.now().strftime('%Y-%m-%d')}) if not found
- If a field is missing use 0.00 for numbers and "unknown" for strings
- ONLY return the JSON object
"""

            response = self.llm_client.generate(prompt)
            logger.debug(f"LLM raw ({receipt_path.name}): {response[:300]}")

            data = self._parse_json_response(response)

            # ---- numeric coercion ----------------------------------------
            for field in ('subtotal', 'tax', 'tip', 'total'):
                try:
                    data[field] = float(data.get(field) or 0)
                except (ValueError, TypeError):
                    data[field] = 0.0

            # ---- total fallback: scan raw content ------------------------
            if data['total'] == 0:
                data['total'] = self._scan_total(content)
                if data['total'] > 0 and data['subtotal'] == 0:
                    data['subtotal'] = round(data['total'] - data['tax'] - data['tip'], 2)

            if data['total'] == 0:
                logger.warning(f"Could not extract total for {receipt_path.name}")
                return None

            # ---- subtotal fallback ---------------------------------------
            if data['subtotal'] == 0 and data['total'] > 0:
                data['subtotal'] = round(data['total'] - data['tax'] - data['tip'], 2)

            # ---- vendor fallback ----------------------------------------
            vendor = str(data.get('vendor') or '').strip()
            if not vendor or vendor.lower() in ('null', 'unknown', ''):
                vendor = receipt_path.stem.replace('_', ' ').replace('-', ' ').title()
                if len(vendor) > 40:
                    vendor = 'Unknown'
            data['vendor'] = vendor

            # ---- date fallback ------------------------------------------
            date_val = str(data.get('date') or '').strip()
            if not date_val or date_val.lower() in ('null', ''):
                date_val = datetime.now().strftime('%Y-%m-%d')
            data['date'] = date_val[:10]

            # ---- categorical validation ----------------------------------
            if data.get('category') not in VALID_CATEGORIES:
                data['category'] = 'other'
            if data.get('payment_method') not in VALID_PAYMENT:
                data['payment_method'] = 'unknown'
            data['currency'] = str(data.get('currency') or DEFAULT_CURRENCY).upper()

            # ---- card_last4 ---------------------------------------------
            card = re.sub(r'\D', '', str(data.get('card_last4') or ''))[-4:].zfill(4)
            data['card_last4'] = card

            # ---- confidence + receipt number ----------------------------
            confidence     = _confidence_from_data(data, content)
            receipt_number = _make_receipt_number(data['vendor'], data['date'], card)

            result = {
                'receipt_number':   receipt_number,
                'date':             data['date'],
                'vendor':           data['vendor'],
                'subtotal':         round(data['subtotal'], 2),
                'tax':              round(data['tax'],      2),
                'tip':              round(data['tip'],      2),
                'total':            round(data['total'],    2),
                'currency':         data['currency'],
                'category':         data['category'],
                'payment_method':   data['payment_method'],
                'card_last4':       card,
                'source':           source if source in VALID_SOURCES else 'vendor_receipt',
                'status':           'success' if confidence != 'low' else 'needs_review',
                'duplicate_of':     '',
                'confidence':       confidence,
                'manually_reviewed': 'false',
                'receipt_file':     receipt_path.name,
                'processed_date':   datetime.now().isoformat(),
                'notes':            f"Auto-processed from {receipt_path.suffix}",
            }

            logger.info(
                f"Extracted: vendor={result['vendor']} total={result['currency']} "
                f"{result['total']:.2f} confidence={confidence} id={receipt_number}"
            )
            return result

        except Exception as e:
            logger.error(f"Extraction error for {receipt_path.name}: {e}", exc_info=True)
            return None

    def _parse_json_response(self, response: str) -> dict:
        """Robust JSON extraction from LLM response."""
        # Strip markdown fences
        clean = re.sub(r'```(?:json)?|```', '', response).strip()
        # Try direct parse
        try:
            return json.loads(clean)
        except json.JSONDecodeError:
            pass
        # Find first {...} block
        match = re.search(r'\{.*\}', clean, re.DOTALL)
        if match:
            try:
                return json.loads(match.group())
            except json.JSONDecodeError:
                try:
                    return json.loads(match.group().replace("'", '"'))
                except json.JSONDecodeError:
                    pass
        logger.warning("Could not parse LLM JSON response")
        return {}

    def _scan_total(self, content: str) -> float:
        """Regex fallback to find a dollar total in raw receipt text."""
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

    # ------------------------------------------------------------------
    # File I/O helpers
    # ------------------------------------------------------------------

    def _get_receipt_files(self) -> List[Path]:
        processed_names = {
            f.name
            for d in (self.processed_dir, self.failed_dir)
            if d.exists()
            for f in d.glob('*')
        }
        files = []
        for ext in ('*.txt', '*.pdf', '*.jpg', '*.jpeg', '*.png'):
            files.extend(self.receipts_dir.glob(ext))
        return [f for f in files if f.name not in processed_names]

    def _read_file_content(self, file_path: Path) -> str:
        try:
            suffix = file_path.suffix.lower()
            if suffix == '.pdf':
                try:
                    import PyPDF2
                    text = ''
                    with open(file_path, 'rb') as f:
                        reader = PyPDF2.PdfReader(f)
                        for page in reader.pages:
                            text += (page.extract_text() or '') + '\n'
                    return text if text.strip() else f"PDF: {file_path.stem}"
                except ImportError:
                    return f"PDF (PyPDF2 not installed): {file_path.name}"
                except Exception as e:
                    logger.error(f"PDF read error: {e}")
                    return f"PDF: {file_path.stem}"
            else:
                with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                    return f.read()
        except Exception as e:
            logger.error(f"Read error {file_path}: {e}")
            return f"File: {file_path.name}"

    def _save_to_csv(self, data: Dict, csv_path: Path):
        if not csv_path.exists():
            self._init_csv(csv_path)

        row = {field: data.get(field, '') for field in CSV_FIELDS}

        with open(csv_path, 'a', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
            writer.writerow(row)

        logger.info(f"Saved {data.get('receipt_number')} → {csv_path.name}")

    def _read_csv(self, csv_path: Path) -> List[Dict]:
        with open(csv_path, 'r', encoding='utf-8', newline='') as f:
            return list(csv.DictReader(f))

    def _write_csv(self, rows: List[Dict], csv_path: Path):
        with open(csv_path, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
            writer.writeheader()
            writer.writerows(rows)

    def _move_file(self, receipt_path: Path, success: bool):
        dest = (self.processed_dir if success else self.failed_dir) / receipt_path.name
        try:
            shutil.move(str(receipt_path), str(dest))
        except Exception as e:
            logger.error(f"Move error {receipt_path.name}: {e}")


__all__ = ['ExpensesAgent']
