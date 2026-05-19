# ai_agent/agents/credit_card_summary.py

import csv
import logging
from pathlib import Path
from typing import Dict, List, Any

logger = logging.getLogger(__name__)


class CreditCardSummary:
    def __init__(self, output_dir: Path, usd_to_cad_rate: float = 1.35):
        self.output_dir = Path(output_dir)
        self.usd_to_cad_rate = usd_to_cad_rate
        logger.info(f"CreditCardSummary initialized with output_dir: {output_dir}")
    
    def get_summary_up_to_date(self) -> Dict[str, Any]:
        """Get summary of all credit card transactions"""
        logger.info("Getting credit card summary...")
        
        # Find all CSV files
        csv_files = list(self.output_dir.glob("credit_details_*.csv"))
        logger.info(f"Found {len(csv_files)} CSV files: {[f.name for f in csv_files]}")
        
        if not csv_files:
            return {
                "status": "no_data",
                "message": "No credit card data found. Please run /process_credit_cards first."
            }
        
        all_transactions = []
        
        for csv_path in csv_files:
            try:
                with open(csv_path, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        if row.get('is_credit', 'No') == 'No':
                            all_transactions.append({
                                'date': row.get('date', ''),
                                'bank': row.get('bank', ''),
                                'merchant': row.get('merchant', ''),
                                'category': row.get('category', 'other'),
                                'amount': float(row.get('amount', 0)),
                                'currency': row.get('currency', 'CAD'),
                            })
                logger.info(f"Loaded {len(all_transactions)} total transactions so far")
            except Exception as e:
                logger.error(f"Error reading {csv_path}: {e}")
        
        if not all_transactions:
            return {
                "status": "no_data",
                "message": "No transactions found in CSV files"
            }
        
        # Calculate totals
        total_cad = sum(t['amount'] for t in all_transactions if t['currency'] == 'CAD')
        total_usd = sum(t['amount'] for t in all_transactions if t['currency'] == 'USD')
        total_converted = total_cad + (total_usd * self.usd_to_cad_rate)
        
        # By bank
        by_bank = {}
        for t in all_transactions:
            amount_cad = t['amount'] if t['currency'] == 'CAD' else t['amount'] * self.usd_to_cad_rate
            by_bank[t['bank']] = by_bank.get(t['bank'], 0) + amount_cad
        
        # By category
        by_category = {}
        for t in all_transactions:
            amount_cad = t['amount'] if t['currency'] == 'CAD' else t['amount'] * self.usd_to_cad_rate
            by_category[t['category']] = by_category.get(t['category'], 0) + amount_cad
        
        # By month
        by_month = {}
        for t in all_transactions:
            if t['date']:
                month_key = t['date'][:7]
                amount_cad = t['amount'] if t['currency'] == 'CAD' else t['amount'] * self.usd_to_cad_rate
                by_month[month_key] = by_month.get(month_key, 0) + amount_cad
        
        # Top merchants
        merchant_spending = {}
        for t in all_transactions:
            amount_cad = t['amount'] if t['currency'] == 'CAD' else t['amount'] * self.usd_to_cad_rate
            merchant_spending[t['merchant']] = merchant_spending.get(t['merchant'], 0) + amount_cad
        
        top_merchants = sorted(merchant_spending.items(), key=lambda x: x[1], reverse=True)[:10]
        
        return {
            "status": "success",
            "total_transactions": len(all_transactions),
            "total_spent_cad": round(total_cad, 2),
            "total_spent_usd": round(total_usd, 2),
            "total_spent_cad_converted": round(total_converted, 2),
            "usd_to_cad_rate": self.usd_to_cad_rate,
            "by_bank": dict(sorted(by_bank.items(), key=lambda x: x[1], reverse=True)),
            "by_category": dict(sorted(by_category.items(), key=lambda x: x[1], reverse=True)),
            "by_month": dict(sorted(by_month.items())),
            "top_merchants": [{"merchant": m, "amount": round(a, 2)} for m, a in top_merchants[:5]],
        }
    
    def format_for_telegram(self, summary: Dict[str, Any]) -> str:
        """Format summary for Telegram display"""
        if summary.get('status') != 'success':
            return f"📊 {summary.get('message', 'No data available')}"
        
        lines = []
        lines.append("💳 *CREDIT CARD SUMMARY*")
        lines.append("=" * 30)
        lines.append("")
        lines.append(f"📊 *Totals:*")
        lines.append(f"  • Transactions: {summary['total_transactions']}")
        lines.append(f"  • CAD Spent: ${summary['total_spent_cad']:.2f}")
        lines.append(f"  • USD Spent: ${summary['total_spent_usd']:.2f}")
        lines.append(f"  • *Total (CAD):* ${summary['total_spent_cad_converted']:.2f}")
        lines.append("")
        lines.append(f"🏦 *By Bank:*")
        # Show ALL banks (not just first 5)
        for bank, amount in summary['by_bank'].items():
            lines.append(f"  • {bank}: ${amount:.2f}")
        lines.append("")
        lines.append(f"🏷️ *By Category:*")
        for cat, amount in list(summary['by_category'].items())[:5]:
            lines.append(f"  • {cat}: ${amount:.2f}")
        lines.append("")
        lines.append(f"🏆 *Top Merchants:*")
        for m in summary['top_merchants'][:5]:
            lines.append(f"  • {m['merchant'][:25]}: ${m['amount']:.2f}")
        
        return "\n".join(lines)


__all__ = ['CreditCardSummary']