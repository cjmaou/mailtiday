#!/usr/bin/env python3
# ============================================================
# Script: migrate_receipts_to_json.py
# Location: ai_agent/scripts/migrate_receipts_to_json.py
#
# Purpose: Convert old plain-text receipts (input/receipts/*.txt) into
#          the new structured JSON receipt schema used by the
#          gmail → expenses pipeline.
#
# Why: ExpensesAgent historically re-extracted everything from .txt
#      files with an LLM call every time. The new schema is:
#
#        {
#          "schema_version": "1.0",
#          "source": "email_receipt" | "manual_receipt" | "migrated_txt",
#          "extracted": {"vendor", "amount", "date", "card_last4",
#                        "currency", "category"},
#          "extraction_method": "...",
#          "raw_body_snippet": "...",
#          "written_at": "..."
#        }
#
#      This script reads each .txt file, runs the SAME extraction
#      ExpensesAgent already uses (LLM + regex fallback), and writes
#      one JSON file per receipt. Originals are archived, never deleted.
#
# Usage:
#   python scripts/migrate_receipts_to_json.py              # dry run
#   python scripts/migrate_receipts_to_json.py --confirm    # write files
#   python scripts/migrate_receipts_to_json.py --confirm --delete-originals
# ============================================================

import sys
import os
import re
import json
import argparse
import shutil
import logging
from pathlib import Path
from datetime import datetime

parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, parent_dir)
os.chdir(parent_dir)

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(message)s")
logger = logging.getLogger("migrate_receipts")

from config.settings import get_settings
from utils.llm_utils import LLMClient


VALID_CATEGORIES = {
    'food', 'grocery', 'transport', 'shopping', 'entertainment',
    'utilities', 'health', 'travel', 'subscription', 'service', 'other',
}


def parse_json_from_llm(text: str) -> dict:
    """Same tolerant JSON parsing pattern used throughout the project."""
    clean = re.sub(r'```(?:json)?|```', '', text).strip()
    try:
        return json.loads(clean)
    except Exception:
        m = re.search(r'\{.*\}', clean, re.DOTALL)
        if m:
            try:
                return json.loads(m.group())
            except Exception:
                pass
    return {}


def scan_total_fallback(content: str) -> float:
    """Regex fallback if LLM extraction fails — mirrors ExpensesAgent._scan_total."""
    patterns = [
        r'TOTAL\s*[:\$]\s*(\d+\.\d{2})',
        r'Total\s+Due\s*[:\$]\s*(\d+\.\d{2})',
        r'Amount\s+Due\s*[:\$]\s*(\d+\.\d{2})',
        r'Grand\s+Total\s*[:\$]\s*(\d+\.\d{2})',
        r'Total\s*[:\$]\s*(\d+\.\d{2})',
        r'\$\s*(\d+\.\d{2})',
    ]
    for pat in patterns:
        m = re.search(pat, content, re.IGNORECASE)
        if m:
            return float(m.group(1))
    return 0.0


def extract_receipt_fields(content: str, llm_client, filename: str) -> dict:
    """Extract vendor/amount/date/etc from raw receipt text via LLM + fallback."""
    prompt = f"""Extract receipt information. Return ONLY JSON.

Receipt:
{content[:2000]}

Return: {{"vendor": "store name", "total": 0.00, "tax": 0.00, "category": "food/grocery/shopping/service/other", "date": "YYYY-MM-DD", "card_last4": "0000", "currency": "CAD"}}
"""
    data = {}
    try:
        response = llm_client.generate(prompt)
        data = parse_json_from_llm(response)
    except Exception as e:
        logger.warning(f"  LLM extraction failed for {filename}: {e}")

    try:
        amount = float(data.get("total", 0) or 0)
    except (ValueError, TypeError):
        amount = 0.0

    if amount <= 0:
        amount = scan_total_fallback(content)
        if amount > 0:
            logger.info(f"  💰 Regex fallback found amount: ${amount:.2f}")

    vendor = str(data.get("vendor", "") or "").strip() or "Unknown"
    date   = str(data.get("date", "") or "").strip()[:10]
    if not date or date.lower() == "null":
        date = datetime.now().strftime("%Y-%m-%d")

    category = data.get("category", "other")
    if category not in VALID_CATEGORIES:
        category = "other"

    card_last4 = re.sub(r"\D", "", str(data.get("card_last4", "") or ""))[-4:].zfill(4)
    currency   = str(data.get("currency", "") or "CAD").upper()

    return {
        "vendor": vendor,
        "amount": round(amount, 2),
        "date": date,
        "card_last4": card_last4,
        "currency": currency,
        "category": category,
    }


def build_json_receipt(txt_path: Path, extracted: dict, content: str) -> dict:
    return {
        "schema_version": "1.0",
        "source": "migrated_txt",
        "original_filename": txt_path.name,
        "sender": "",
        "subject": txt_path.stem,
        "is_forwarded": False,
        "extracted": extracted,
        "extraction_method": "migration_script",
        "raw_body_snippet": content[:500],
        "written_at": datetime.now().isoformat(timespec="seconds"),
    }


def main():
    parser = argparse.ArgumentParser(
        description="Migrate old .txt receipts to the new JSON receipt schema."
    )
    parser.add_argument("--confirm", action="store_true",
                         help="Actually write JSON files and archive originals (default: dry run)")
    parser.add_argument("--delete-originals", action="store_true",
                         help="Delete .txt originals after successful migration "
                              "(default: move to receipts/_migrated_txt_archive/)")
    parser.add_argument("--receipts-dir", default=None,
                         help="Override receipts directory (default: settings.receipts_dir)")
    args = parser.parse_args()

    settings = get_settings()
    receipts_dir = Path(args.receipts_dir or settings.receipts_dir)

    if not receipts_dir.exists():
        logger.error(f"Receipts directory not found: {receipts_dir}")
        sys.exit(1)

    txt_files = sorted(receipts_dir.glob("*.txt"))
    # Skip files already inside processed/failed/email_receipts subfolders —
    # glob with no recursion already excludes those, but double-check just in case.
    txt_files = [f for f in txt_files if f.is_file()]

    if not txt_files:
        logger.info(f"No .txt receipts found in {receipts_dir} — nothing to migrate.")
        return

    logger.info("=" * 70)
    logger.info(f"Found {len(txt_files)} .txt receipt(s) in {receipts_dir}")
    logger.info(f"Mode: {'CONFIRM (writing files)' if args.confirm else 'DRY RUN (no changes)'}")
    logger.info("=" * 70)

    llm_client = LLMClient(settings) if args.confirm else None
    # In dry-run mode we still want to show what extraction WOULD find,
    # so build the client either way unless that's expensive — LLMClient
    # init is cheap (just stores config), so build it regardless.
    if llm_client is None:
        llm_client = LLMClient(settings)

    archive_dir = receipts_dir / "_migrated_txt_archive"

    migrated, skipped, failed = 0, 0, 0

    for txt_path in txt_files:
        logger.info(f"\n--- {txt_path.name} ---")
        try:
            content = txt_path.read_text(encoding="utf-8", errors="ignore")
        except Exception as e:
            logger.error(f"  Could not read file: {e}")
            failed += 1
            continue

        if not content.strip():
            logger.info("  Empty file — skipping")
            skipped += 1
            continue

        extracted = extract_receipt_fields(content, llm_client, txt_path.name)

        if extracted["amount"] <= 0:
            logger.warning(f"  No amount found — skipping (left as .txt for manual review)")
            skipped += 1
            continue

        logger.info(
            f"  → vendor={extracted['vendor']!r} amount=${extracted['amount']:.2f} "
            f"date={extracted['date']} category={extracted['category']}"
        )

        receipt_json = build_json_receipt(txt_path, extracted, content)
        json_filename = f"migrated_{txt_path.stem}.json"
        json_path = receipts_dir / json_filename

        if not args.confirm:
            logger.info(f"  [dry run] would write: {json_path.name}")
            migrated += 1
            continue

        try:
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump(receipt_json, f, indent=2, ensure_ascii=False)
            logger.info(f"  ✅ wrote: {json_path.name}")

            if args.delete_originals:
                txt_path.unlink()
                logger.info(f"  🗑️  deleted original: {txt_path.name}")
            else:
                archive_dir.mkdir(parents=True, exist_ok=True)
                shutil.move(str(txt_path), str(archive_dir / txt_path.name))
                logger.info(f"  📦 archived original to: _migrated_txt_archive/{txt_path.name}")

            migrated += 1

        except Exception as e:
            logger.error(f"  ❌ Failed to write JSON: {e}")
            failed += 1

    logger.info("\n" + "=" * 70)
    logger.info(f"Done. migrated={migrated} skipped={skipped} failed={failed}")
    if not args.confirm:
        logger.info("This was a DRY RUN — re-run with --confirm to actually write files:")
        logger.info("    python scripts/migrate_receipts_to_json.py --confirm")
    logger.info("=" * 70)


if __name__ == "__main__":
    main()
