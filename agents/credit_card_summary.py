# ai_agent/agents/credit_card_summary.py - With markdown-safe formatting

import csv
import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class CreditCardSummary:
    """
    Reads credit_details_YYYY_MM.csv files from output/credits/ and
    produces summary dicts for Telegram display or JSON export.
    """

    def __init__(self, output_dir: Path, usd_to_cad_rate: float = 1.35):
        self.output_dir = Path(output_dir)
        self.usd_to_cad_rate = usd_to_cad_rate
        logger.info(f"CreditCardSummary — credits dir: {self.output_dir}")

    def _clean_for_markdown(self, text: str) -> str:
        """Remove special characters that break Telegram markdown"""
        if not text:
            return ""
        # Remove special characters
        text = re.sub(r'[®™©★♥☆✓✔]', '', text)
        # Escape remaining special markdown characters
        markdown_chars = r'[_*[\]()~`>#+=|{}.!-]'
        text = re.sub(f'([{re.escape(markdown_chars)}])', r'\\\1', text)
        return text

    # =========================================================
    # Core summary
    # =========================================================

    def get_summary_up_to_date(
        self,
        year: Optional[int] = None,
        month: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Summarise all credit-card transactions up to given year/month"""
        csv_files = sorted(self.output_dir.glob("credit_details_*.csv"))
        if not csv_files:
            return {
                "status": "no_data",
                "message": "No credit card data found. Run /process_credit_cards first.",
            }

        ceiling = None
        if year and month:
            ceiling = f"{year}_{month:02d}"
        elif year:
            ceiling = f"{year}_12"

        all_transactions: List[Dict] = []
        for csv_path in csv_files:
            stem_parts = csv_path.stem.split('_')
            if len(stem_parts) >= 4:
                file_key = f"{stem_parts[2]}_{stem_parts[3]}"
                if ceiling and file_key > ceiling:
                    continue
            try:
                with open(csv_path, encoding='utf-8', newline='') as f:
                    for row in csv.DictReader(f):
                        if row.get('is_credit', 'No') == 'No':
                            try:
                                amount = float(row.get('amount', 0))
                            except (ValueError, TypeError):
                                amount = 0.0
                            
                            # Clean merchant name for markdown
                            merchant = row.get('merchant', '')
                            merchant = self._clean_for_markdown(merchant)
                            
                            all_transactions.append({
                                'date': row.get('date', ''),
                                'bank': self._clean_for_markdown(row.get('bank', '')),
                                'merchant': merchant,
                                'category': self._clean_for_markdown(row.get('category', 'other')),
                                'amount': amount,
                                'currency': row.get('currency', 'CAD'),
                            })
            except Exception as e:
                logger.error(f"Error reading {csv_path}: {e}")

        if not all_transactions:
            return {"status": "no_data", "message": "No charge transactions found"}

        def _cad(t: Dict) -> float:
            return t['amount'] if t['currency'] == 'CAD' else t['amount'] * self.usd_to_cad_rate

        total_cad = sum(t['amount'] for t in all_transactions if t['currency'] == 'CAD')
        total_usd = sum(t['amount'] for t in all_transactions if t['currency'] == 'USD')
        total_converted = total_cad + total_usd * self.usd_to_cad_rate

        by_bank: Dict[str, float] = {}
        by_cat: Dict[str, float] = {}
        by_month: Dict[str, float] = {}
        by_merchant: Dict[str, float] = {}

        for t in all_transactions:
            amt = _cad(t)
            by_bank[t['bank']] = by_bank.get(t['bank'], 0) + amt
            by_cat[t['category']] = by_cat.get(t['category'], 0) + amt
            by_merchant[t['merchant']] = by_merchant.get(t['merchant'], 0) + amt
            mk = t['date'][:7] if t.get('date') else 'unknown'
            by_month[mk] = by_month.get(mk, 0) + amt

        top_merchants = sorted(by_merchant.items(), key=lambda x: -x[1])[:10]

        return {
            "status": "success",
            "generated_at": datetime.now().isoformat(),
            "filter": ceiling or "all",
            "total_transactions": len(all_transactions),
            "total_spent_cad": round(total_cad, 2),
            "total_spent_usd": round(total_usd, 2),
            "total_spent_cad_converted": round(total_converted, 2),
            "usd_to_cad_rate": self.usd_to_cad_rate,
            "by_bank": dict(sorted(by_bank.items(), key=lambda x: -x[1])),
            "by_category": dict(sorted(by_cat.items(), key=lambda x: -x[1])),
            "by_month": dict(sorted(by_month.items())),
            "top_merchants": [
                {"merchant": self._clean_for_markdown(m), "amount": round(a, 2)} for m, a in top_merchants
            ],
        }

    # =========================================================
    # Export
    # =========================================================

    def export_summary(self, summary: Dict[str, Any]) -> Optional[Path]:
        """Write summary dict to JSON file"""
        if summary.get('status') != 'success':
            return None
        now = datetime.now()
        path = self.output_dir / f"credit_summary_{now.strftime('%Y_%m')}.json"
        try:
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(summary, f, indent=2, default=str)
            logger.info(f"Exported summary → {path.name}")
            return path
        except Exception as e:
            logger.error(f"Export failed: {e}")
            return None

    # =========================================================
    # Telegram formatter (markdown-safe)
    # =========================================================

    def format_for_telegram(self, summary: Dict[str, Any]) -> str:
        """Format summary for Telegram with markdown-safe output"""
        if summary.get('status') != 'success':
            return f"📊 {summary.get('message', 'No data available')}"

        lines = [
            "💳 *CREDIT CARD SUMMARY*",
            "─" * 28,
            "",
            "📊 *Totals*",
            f"  • Transactions : {summary['total_transactions']}",
            f"  • CAD spent    : ${summary['total_spent_cad']:.2f}",
            f"  • USD spent    : ${summary['total_spent_usd']:.2f}",
            f"  • *Total (CAD) : ${summary['total_spent_cad_converted']:.2f}*",
            "",
            "🏦 *By Bank*",
        ]
        
        for bank, amt in summary['by_bank'].items():
            lines.append(f"  • {bank}: ${amt:.2f}")

        lines += ["", "🏷️ *By Category*"]
        for cat, amt in list(summary['by_category'].items())[:6]:
            lines.append(f"  • {cat}: ${amt:.2f}")

        lines += ["", "📅 *By Month*"]
        for mk, amt in list(summary['by_month'].items())[-6:]:
            lines.append(f"  • {mk}: ${amt:.2f}")

        lines += ["", "🏆 *Top Merchants*"]
        for m in summary['top_merchants'][:5]:
            # Merchant name is already cleaned for markdown
            lines.append(f"  • {m['merchant'][:28]}: ${m['amount']:.2f}")

        return "\n".join(lines)


__all__ = ['CreditCardSummary']