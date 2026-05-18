# ai_agent/agents/receipt_generator.py
#
# Generates a plain-text receipt file for a bank-transaction email.
# Called by gmail_subgraph › generate_receipt node.
#
# Output filename  : <VENDOR><YYYYMMDD>-<card_last4>-<3 random digits>.txt
# Output location  : settings.receipts_dir  (inputs/receipts/)
# Receipt number   : same stem as filename, e.g. AMZN20260512-4242-017

import logging
import random
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Receipt number
# ---------------------------------------------------------------------------

def make_receipt_number(vendor: str, date_str: str, card_last4: str) -> str:
    """
    <VENDOR_ABBREV><YYYYMMDD>-<card_last4>-<3 random digits>

    Examples
    --------
    AMZN20260512-4242-017
    SBUX20260101-1234-993
    """
    abbrev = re.sub(r"[^A-Z]", "", vendor.upper())[:4] or "UNKN"
    try:
        d = datetime.strptime(date_str[:10], "%Y-%m-%d").strftime("%Y%m%d")
    except (ValueError, TypeError):
        d = datetime.now().strftime("%Y%m%d")
    last4  = re.sub(r"\D", "", str(card_last4))[-4:].zfill(4)
    suffix = f"{random.randint(0, 999):03d}"
    return f"{abbrev}{d}-{last4}-{suffix}"


# ---------------------------------------------------------------------------
# LLM-assisted detail extraction
# ---------------------------------------------------------------------------

def _extract_details(llm_client, raw_email: str, vendor: str,
                     amount: float, date: str, card_last4: str) -> Dict:
    """
    Ask the LLM to fill in any missing receipt details from the raw email text.
    Returns a dict with keys: vendor, amount, date, card_last4, description,
    category, currency.
    Falls back to the provided values if extraction fails.
    """
    if not llm_client:
        return {
            "vendor": vendor, "amount": amount, "date": date,
            "card_last4": card_last4, "description": "Purchase",
            "category": "other", "currency": "CAD",
        }

    prompt = f"""Extract bank transaction details from this email text.
Return ONLY valid JSON, no markdown.

Email:
{raw_email[:1000]}

Return exactly:
{{
  "vendor": "{vendor or 'Unknown'}",
  "amount": {amount or 0.0},
  "date": "{date or datetime.now().strftime('%Y-%m-%d')}",
  "card_last4": "{card_last4 or '0000'}",
  "description": "brief purchase description",
  "category": "food",
  "currency": "CAD"
}}

Rules:
- category: food | grocery | transport | shopping | entertainment | other
- currency: default CAD unless explicitly stated
- description: 1-line purchase description, max 60 chars
- Keep provided values if they look correct; improve only if email contradicts them
"""
    try:
        import json, re as _re
        response = llm_client.generate(prompt)
        clean    = _re.sub(r"```(?:json)?|```", "", response).strip()
        data     = json.loads(clean)
        return {
            "vendor":      str(data.get("vendor")      or vendor   or "Unknown"),
            "amount":      float(data.get("amount")    or amount   or 0.0),
            "date":        str(data.get("date")        or date     or datetime.now().strftime("%Y-%m-%d"))[:10],
            "card_last4":  re.sub(r"\D", "", str(data.get("card_last4") or card_last4 or "0000"))[-4:].zfill(4),
            "description": str(data.get("description") or "Purchase")[:80],
            "category":    str(data.get("category")    or "other"),
            "currency":    str(data.get("currency")    or "CAD").upper(),
        }
    except Exception as e:
        logger.warning(f"LLM detail extraction failed, using fallback: {e}")
        return {
            "vendor": vendor or "Unknown",
            "amount": amount or 0.0,
            "date":   date   or datetime.now().strftime("%Y-%m-%d"),
            "card_last4": re.sub(r"\D", "", str(card_last4 or "0000"))[-4:].zfill(4),
            "description": "Purchase",
            "category": "other",
            "currency": "CAD",
        }


# ---------------------------------------------------------------------------
# Receipt body
# ---------------------------------------------------------------------------

_TEMPLATE = """\
================================================================================
                              TRANSACTION RECEIPT
================================================================================

Receipt Number : {receipt_number}
Generated      : {generated_at}

--------------------------------------------------------------------------------
VENDOR INFORMATION
--------------------------------------------------------------------------------
Vendor         : {vendor}
Category       : {category}
Description    : {description}

--------------------------------------------------------------------------------
PAYMENT DETAILS
--------------------------------------------------------------------------------
Transaction Date : {date}
Amount           : {currency} {amount:.2f}
Payment Method   : Credit card ending in {card_last4}

--------------------------------------------------------------------------------
NOTES
--------------------------------------------------------------------------------
This receipt was automatically generated from a bank transaction notification.
Original email received and processed by AI agent.

Source         : bank_transaction
Confidence     : {confidence}

================================================================================
                        END OF RECEIPT — KEEP FOR YOUR RECORDS
================================================================================
"""


def _build_receipt_text(details: Dict, receipt_number: str, confidence: str) -> str:
    return _TEMPLATE.format(
        receipt_number = receipt_number,
        generated_at   = datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        vendor         = details["vendor"],
        category       = details["category"],
        description    = details["description"],
        date           = details["date"],
        currency       = details["currency"],
        amount         = details["amount"],
        card_last4     = details["card_last4"],
        confidence     = confidence,
    )


# ---------------------------------------------------------------------------
# Confidence heuristic
# ---------------------------------------------------------------------------

def _confidence(vendor: str, amount: float, date: str) -> str:
    score = 0
    if vendor and vendor.lower() not in ("unknown", ""):
        score += 1
    if amount and amount > 0:
        score += 1
    if date and date not in ("", "1970-01-01"):
        score += 1
    return "high" if score == 3 else ("medium" if score >= 2 else "low")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def generate_receipt(
    vendor:     str,
    amount:     float,
    date:       str,
    card_last4: str,
    out_dir:    Path,
    llm_client  = None,
    raw_email:  str = "",
) -> Dict[str, Any]:
    """
    Generate a plain-text receipt for a bank transaction and write it to
    out_dir.

    Parameters
    ----------
    vendor, amount, date, card_last4 : values extracted by classify_email node
    out_dir     : Path  — destination folder (settings.receipts_dir)
    llm_client  : optional LLM wrapper for detail enrichment
    raw_email   : raw email headers/body text for context

    Returns
    -------
    dict with keys:
        receipt_number, path, vendor, amount, date, card_last4,
        category, currency, description, confidence, source
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Enrich via LLM if possible
    details = _extract_details(llm_client, raw_email, vendor, amount, date, card_last4)

    conf           = _confidence(details["vendor"], details["amount"], details["date"])
    receipt_number = make_receipt_number(details["vendor"], details["date"], details["card_last4"])
    body           = _build_receipt_text(details, receipt_number, conf)

    fname    = f"{receipt_number}.txt"
    out_path = out_dir / fname

    # Avoid clobbering if suffix collides (extremely unlikely but safe)
    counter = 0
    while out_path.exists():
        counter += 1
        out_path = out_dir / f"{receipt_number}_{counter}.txt"

    out_path.write_text(body, encoding="utf-8")
    logger.info(f"Receipt written → {out_path}")

    return {
        "receipt_number": receipt_number,
        "path":           str(out_path),
        "vendor":         details["vendor"],
        "amount":         details["amount"],
        "date":           details["date"],
        "card_last4":     details["card_last4"],
        "category":       details["category"],
        "currency":       details["currency"],
        "description":    details["description"],
        "confidence":     conf,
        "source":         "bank_transaction",
    }


__all__ = ["generate_receipt", "make_receipt_number"]
