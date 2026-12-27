from __future__ import annotations
# ai_agent/utils/billing_period.py

import re
from datetime import datetime
from pathlib import Path
from typing import Optional, Tuple, Dict
import logging

logger = logging.getLogger(__name__)


class BillingPeriodHandler:
    """Determine which billing month a credit card statement belongs to."""

    BILLING_RULES: Dict[str, Dict] = {
        'rbc':         {'closing_day': 14, 'name': 'RBC'},
        'amex':        {'closing_day': 15, 'name': 'American Express'},
        'rogers':      {'closing_day': 7,  'name': 'Rogers'},
        'capital_one': {'closing_day': 21, 'name': 'Capital One'},
        'td':          {'closing_day': 16, 'name': 'TD'},
        'bmo':         {'closing_day': 19, 'name': 'BMO'},
        'cibc':        {'closing_day': 18, 'name': 'CIBC'},
        'scotiabank':  {'closing_day': 23, 'name': 'Scotiabank'},
    }

    MONTH_MAP: Dict[str, int] = {
        'jan': 1, 'january': 1, 'feb': 2, 'february': 2,
        'mar': 3, 'march': 3,   'apr': 4, 'april': 4,
        'may': 5,               'jun': 6, 'june': 6,
        'jul': 7, 'july': 7,   'aug': 8, 'august': 8,
        'sep': 9, 'september': 9, 'oct': 10, 'october': 10,
        'nov': 11, 'november': 11, 'dec': 12, 'december': 12,
    }

    def determine_target_month(
        self, file_path: Path, pdf_content: str = ""
    ) -> Tuple[int, int]:
        """
        Return (year, month) for a statement file.

        Priority:
        1. Filename  — most reliable when user names files correctly
        2. PDF text  — looks for statement/closing date headers
        3. Bank rule — closing day + filename date as fallback
        """
        logger.debug(f"Determining target month for: {file_path.name}")

        target = self._parse_filename(file_path)
        if target:
            logger.debug(f"  → Filename: {target[0]}-{target[1]:02d}")
            return target

        if pdf_content:
            target = self._extract_from_pdf(pdf_content)
            if target:
                logger.debug(f"  → PDF content: {target[0]}-{target[1]:02d}")
                return target

        target = self._calculate_from_rules(file_path)
        logger.debug(f"  → Bank rule fallback: {target[0]}-{target[1]:02d}")
        return target

    # ------------------------------------------------------------------

    def _parse_filename(self, file_path: Path) -> Optional[Tuple[int, int]]:
        filename = file_path.stem.lower()
        patterns = [
            r'(\d{4})[_\-](\d{2})',          # 2026_05, 2026-05
            r'(\d{2})[_\-](\d{4})',          # 05_2026, 05-2026
            r'([a-z]+)[_\-](\d{4})',         # may_2026
            r'(\d{4})[_\-]([a-z]+)',         # 2026_may
            r'(\d{4})(\d{2})(?=\D|$)',       # 202605 (no trailing digits)
        ]
        for pattern in patterns:
            m = re.search(pattern, filename)
            if not m:
                continue
            g = m.groups()
            if g[0].isdigit() and len(g[0]) == 4:
                year  = int(g[0])
                month = int(g[1]) if g[1].isdigit() else self.MONTH_MAP.get(g[1], 0)
            elif g[1].isdigit() and len(g[1]) == 4:
                year  = int(g[1])
                month = int(g[0]) if g[0].isdigit() else self.MONTH_MAP.get(g[0], 0)
            else:
                continue
            if 1 <= month <= 12 and 2000 <= year <= 2100:
                return (year, month)
        return None

    def _extract_from_pdf(self, pdf_content: str) -> Optional[Tuple[int, int]]:
        """
        Look for statement/closing date in PDF text.
        Uses re.DOTALL so the date can appear on the next line.
        Tries both YYYY-MM-DD and DD/MM/YYYY and MMM DD, YYYY formats.
        """
        label_patterns = [
            r'(?:Statement|Billing|Closing|Statement\s+Closing|Period\s+Covered|Statement)\s+(?:Period|Date|End)[:\s]+',
        ]
        date_patterns = [
            r'(\d{4})[-/](\d{1,2})[-/]\d{1,2}',          # YYYY-MM-DD
            r'(\d{1,2})[-/](\d{1,2})[-/](\d{4})',        # DD/MM/YYYY or MM/DD/YYYY
            r'([A-Za-z]+)\s+\d{1,2},?\s+(\d{4})',        # May 14, 2026
        ]

        for label in label_patterns:
            # Look up to 120 chars after the label
            m = re.search(label + r'(.{0,120})', pdf_content, re.IGNORECASE | re.DOTALL)
            if not m:
                continue
            snippet = m.group(1)
            for dp in date_patterns:
                dm = re.search(dp, snippet, re.IGNORECASE)
                if not dm:
                    continue
                groups = dm.groups()
                # YYYY-MM-DD
                if len(groups) == 2 and len(groups[0]) == 4:
                    year, month = int(groups[0]), int(groups[1])
                # DD/MM/YYYY or MM/DD/YYYY — assume MM/DD for North American cards
                elif len(groups) == 3 and len(groups[2]) == 4:
                    year  = int(groups[2])
                    month = int(groups[0])   # month first (MM/DD/YYYY)
                # Month name + year
                elif len(groups) == 2 and not groups[0].isdigit():
                    month = self.MONTH_MAP.get(groups[0].lower()[:3], 0)
                    year  = int(groups[1])
                else:
                    continue
                if 1 <= month <= 12 and 2000 <= year <= 2100:
                    return (year, month)
        return None

    def _calculate_from_rules(self, file_path: Path) -> Tuple[int, int]:
        bank        = self.detect_bank(file_path)
        closing_day = self.BILLING_RULES.get(bank, {}).get('closing_day', 15)

        # Prefer filename date; fall back to today
        ref = self._parse_filename(file_path)
        if ref:
            ref_date = datetime(ref[0], ref[1], 1)
        else:
            ref_date = datetime.now()

        if ref_date.day >= closing_day:
            return (ref_date.year, ref_date.month)
        else:
            prev_month = ref_date.month - 1
            prev_year  = ref_date.year
            if prev_month == 0:
                prev_month = 12
                prev_year -= 1
            return (prev_year, prev_month)

    # ai_agent/utils/billing_period.py - Update detect_bank method

    def detect_bank(self, file_path: Path) -> str:
        """Detect bank from filename"""
        name_lower = file_path.stem.lower()
        
        # Check for Capital One (multiple variations)
        if 'capitalone' in name_lower or 'capital_one' in name_lower or 'capone' in name_lower or 'capital' in name_lower:
            return 'capital_one'
        elif 'rbc' in name_lower:
            return 'rbc'
        elif 'amex' in name_lower or 'american' in name_lower:
            return 'amex'
        elif 'rogers' in name_lower:
            return 'rogers'
        else:
            return 'unknown'

    # keep old name as alias so credit_card_agent.py doesn't break
    def _detect_bank(self, file_path: Path) -> str:
        return self.detect_bank(file_path)

    def get_bank_display_name(self, bank: str) -> str:
        return self.BILLING_RULES.get(bank, {}).get('name', bank.upper())


__all__ = ['BillingPeriodHandler']