# ai_agent/agents/deduplicator.py
#
# Matches generated bank-transaction receipts against existing vendor receipts
# in the monthly expenses CSVs, then calls expenses_agent.deduplicate_against()
# to flag the duplicates.
#
# Matching rules (ALL three must pass):
#   1. Vendor name  — fuzzy match, threshold 82 (rapidfuzz) or simple fallback
#   2. Amount       — within ±$0.02 (rounding / FX)
#   3. Date         — within ±2 days (bank posting delay)

import csv
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Fuzzy matching — graceful fallback if rapidfuzz not installed
# ---------------------------------------------------------------------------

try:
    from rapidfuzz import fuzz as _fuzz
    def _vendor_match(a: str, b: str, threshold: int = 82) -> bool:
        score = _fuzz.token_set_ratio(a.lower(), b.lower())
        return score >= threshold
    logger.debug("rapidfuzz available — using fuzzy vendor matching")
except ImportError:
    logger.warning("rapidfuzz not installed — falling back to simple substring vendor match")
    def _vendor_match(a: str, b: str, threshold: int = 82) -> bool:
        a, b = a.lower().strip(), b.lower().strip()
        if not a or not b:
            return False
        # simple: one is a substring of the other, or share ≥3 tokens
        if a in b or b in a:
            return True
        toks_a = set(a.split())
        toks_b = set(b.split())
        return len(toks_a & toks_b) >= min(2, min(len(toks_a), len(toks_b)))


# ---------------------------------------------------------------------------
# Amount match
# ---------------------------------------------------------------------------

def _amount_match(a: float, b: float, tolerance: float = 0.02) -> bool:
    try:
        return abs(float(a) - float(b)) <= tolerance
    except (TypeError, ValueError):
        return False


# ---------------------------------------------------------------------------
# Date match
# ---------------------------------------------------------------------------

def _parse_date(s: str) -> Optional[datetime]:
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(str(s)[:10], fmt)
        except (ValueError, TypeError):
            continue
    return None


def _date_match(a: str, b: str, window_days: int = 2) -> bool:
    da, db = _parse_date(a), _parse_date(b)
    if da is None or db is None:
        return False
    return abs((da - db).days) <= window_days


# ---------------------------------------------------------------------------
# Load vendor receipts from all monthly CSVs
# ---------------------------------------------------------------------------

def _load_vendor_receipts(expenses_dir: Path) -> List[Dict]:
    """
    Read all expenses_YYYY_MM.csv files and return rows where
    source == 'vendor_receipt' and status == 'success'.
    """
    rows = []
    for csv_path in sorted(expenses_dir.glob("expenses_*.csv")):
        try:
            with open(csv_path, "r", encoding="utf-8", newline="") as f:
                for row in csv.DictReader(f):
                    if (
                        row.get("source") == "vendor_receipt"
                        and row.get("status") == "success"
                    ):
                        rows.append(row)
        except Exception as e:
            logger.error(f"Could not read {csv_path}: {e}")
    logger.info(f"Loaded {len(rows)} vendor receipts for dedup comparison")
    return rows


# ---------------------------------------------------------------------------
# Core matching
# ---------------------------------------------------------------------------

def _find_vendor_match(
    bank: Dict[str, Any],
    vendor_rows: List[Dict],
    amount_tolerance: float = 0.02,
    date_window: int = 2,
    vendor_threshold: int = 82,
) -> Optional[Dict]:
    """
    Return the first vendor receipt row that matches the bank transaction,
    or None if no match is found.
    """
    for row in vendor_rows:
        if (
            _vendor_match(bank.get("vendor", ""), row.get("vendor", ""), vendor_threshold)
            and _amount_match(bank.get("amount", 0), row.get("total", 0), amount_tolerance)
            and _date_match(bank.get("date", ""), row.get("date", ""), date_window)
        ):
            return row
    return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def deduplicate_receipts(
    generated_receipts: List[Dict[str, Any]],
    expenses_agent,
    amount_tolerance: float = 0.02,
    date_window: int = 2,
    vendor_threshold: int = 82,
) -> List[Dict[str, Any]]:
    """
    For each generated bank-transaction receipt, check if a matching
    vendor receipt already exists in the monthly CSVs.  When a match
    is found:
      - Call expenses_agent.deduplicate_against() to flag the bank row.
      - Return a list of matched pairs for the subgraph state.

    Parameters
    ----------
    generated_receipts : list of dicts returned by receipt_generator.generate_receipt()
    expenses_agent     : ExpensesAgent instance (provides expenses_dir + deduplicate_against())
    amount_tolerance   : float — max $ difference to still count as a match
    date_window        : int   — max day difference between bank posting and receipt date
    vendor_threshold   : int   — fuzzy match score threshold (0-100)

    Returns
    -------
    list of dicts: [{"bank_receipt_number": ..., "vendor_receipt_number": ...}, ...]
    """
    if not generated_receipts:
        logger.info("deduplicator: no bank receipts to check")
        return []

    expenses_dir   = Path(expenses_agent.expenses_dir)
    vendor_rows    = _load_vendor_receipts(expenses_dir)
    matched_pairs  = []

    for bank in generated_receipts:
        bank_rn = bank.get("receipt_number", "")
        if not bank_rn:
            logger.warning("deduplicator: bank receipt missing receipt_number, skipping")
            continue

        match = _find_vendor_match(
            bank          = bank,
            vendor_rows   = vendor_rows,
            amount_tolerance = amount_tolerance,
            date_window   = date_window,
            vendor_threshold = vendor_threshold,
        )

        if match:
            vendor_rn = match.get("receipt_number", "")
            logger.info(
                f"DUPLICATE: bank {bank_rn} matches vendor {vendor_rn} "
                f"({bank.get('vendor')} / {bank.get('amount')} / {bank.get('date')})"
            )
            try:
                expenses_agent.deduplicate_against(
                    bank_receipt_number   = bank_rn,
                    vendor_receipt_number = vendor_rn,
                    bank_date             = bank.get("date", ""),
                )
                matched_pairs.append({
                    "bank_receipt_number":   bank_rn,
                    "vendor_receipt_number": vendor_rn,
                    "vendor":  bank.get("vendor"),
                    "amount":  bank.get("amount"),
                    "date":    bank.get("date"),
                })
            except Exception as e:
                logger.error(f"deduplicate_against failed for {bank_rn}: {e}")
        else:
            logger.info(
                f"No duplicate found for bank {bank_rn} "
                f"({bank.get('vendor')} / {bank.get('amount')} / {bank.get('date')})"
            )

    logger.info(
        f"Deduplication complete: {len(matched_pairs)}/{len(generated_receipts)} "
        f"bank receipts matched to vendor receipts"
    )
    return matched_pairs


__all__ = ["deduplicate_receipts"]
