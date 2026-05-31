# ai_agent/agents/gmail/classify.py

"""LLM-based email classification node."""
import json
import logging
from pathlib import Path
from typing import Dict

from .state import GmailState
from .helpers import (
    get_header, get_email_body, has_attachment,
    extract_forwarded_sender, parse_json_response,
    _normalize_table_body,
)

logger = logging.getLogger(__name__)

# Examples live in a JSON file next to this module so they accumulate over time
# without requiring code edits. Path is resolved relative to this file.
_EXAMPLES_FILE = Path(__file__).parent / "classification_examples.json"


def _load_examples() -> list:
    """Load classification examples from disk. Returns empty list if missing."""
    try:
        return json.loads(_EXAMPLES_FILE.read_text(encoding="utf-8"))
    except Exception as e:
        logger.warning(f"Could not load classification examples: {e}")
        return []


def _save_example(snippet: str, description: str, result: dict) -> None:
    """Append a new confirmed example to the examples file."""
    examples = _load_examples()
    # Avoid exact duplicates
    if any(e.get("snippet") == snippet for e in examples):
        return
    examples.append({"description": description, "snippet": snippet, "result": result})
    try:
        _EXAMPLES_FILE.write_text(
            json.dumps(examples, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        logger.info(f"Saved new classification example: {description}")
    except Exception as e:
        logger.warning(f"Could not save classification example: {e}")


def _build_examples_block() -> str:
    """Render the current examples list as numbered prompt lines."""
    examples = _load_examples()
    if not examples:
        return "(no examples loaded)"
    lines = []
    for i, ex in enumerate(examples, 1):
        result_str = json.dumps(ex["result"])
        lines.append(f'{i}. "{ex["snippet"]}" → {result_str}')
    return "\n".join(lines)


_CLASSIFICATION_PROMPT_TEMPLATE = """Analyze this email and extract information. Return ONLY valid JSON.

From: {sender}
Subject: {subject}
Body: {body}

Return EXACTLY this JSON structure (use null if not found):
{{
  "category": "bank_transaction",
  "action": "generate",
  "vendor": "",
  "amount": 0.00,
  "date": "",
  "card_last4": "0000"
}}

RULES:
- category:
  * "bank_transaction" for credit card alerts, purchase notifications, bank statements, payment confirmations, invoice payments, billing receipts showing a dollar amount paid (even if phrased as "payment received" or "your invoice")
  * "vendor_receipt" for emails with PDF/image attachments that are receipts
  * "marketing" for newsletters, promotions, course enrollments, sales, "last chance" emails, webinar invites, educational content trying to sell something
  * "personal" for real people emailing you personally (non-promotional)

- action:
  * "generate" for bank_transaction
  * "download" for vendor_receipt
  * "read" for marketing (mark as read but keep in inbox)
  * "keep" for personal (leave unread)

- amount: Extract the dollar amount (e.g., $271.42 → 271.42) — ONLY for bank_transaction
- vendor: Store name (e.g., "WINE & BEYOND SIGNAL", "Amazon", "Starbucks")

EXAMPLES:
{examples}

IMPORTANT: Marketing emails (newsletters, promotions, course deadlines, sales) should have action="read".

Return ONLY the JSON object."""


EXTRACTION_RETRY_PROMPT = """An email was classified as a bank transaction but the amount or vendor could not be extracted.
Look carefully at the email body and extract the missing fields. Return ONLY valid JSON.

From: {sender}
Subject: {subject}
Body: {body}

Return EXACTLY this JSON structure (use null if not found):
{{
  "vendor": "",
  "amount": 0.00,
  "date": "",
  "card_last4": "0000"
}}

Tips:
- amount: look for Total:, YOUR TOTAL, Amount Paid, or any $X.XX value
- vendor: the merchant or service description (e.g. "Account Payment", "Amazon", "Starbucks")
- Column-spaced rows like "Account Payment   1   $20.95   $20.95" — rightmost dollar value is the total
- "Payment Method: AMEX/VISA" confirms this is a real payment

Return ONLY the JSON object."""


def create_classify_node(llm_client):
    """Create node that classifies emails using LLM."""

    def classify_email(state: GmailState) -> Dict:
        logger.info("gmail.classify › classifying emails with LLM")
        classified = []
        errors = []

        for msg in state.get("raw_messages", []):
            try:
                sender = get_header(msg, "From")
                subject = get_header(msg, "Subject")
                body = get_email_body(msg, 1500)
                has_att = has_attachment(msg)

                forwarded_sender = extract_forwarded_sender(body)
                effective_sender = forwarded_sender if forwarded_sender else sender

                # Build prompt with current examples loaded fresh from disk each batch
                prompt = _CLASSIFICATION_PROMPT_TEMPLATE.format(
                    sender=effective_sender[:200],
                    subject=subject[:200],
                    body=body[:1500],
                    examples=_build_examples_block(),
                )

                response = llm_client.generate(prompt)
                logger.debug(f"LLM response: {response[:300]}")
                data = parse_json_response(response)

                amount = data.get("amount", 0)
                try:
                    amount = float(amount)
                except (ValueError, TypeError):
                    amount = 0

                category = data.get("category", "other")
                action = data.get("action", "")
                vendor = data.get("vendor", "")

                # If classified as a transaction but amount or vendor is missing,
                # make a second focused LLM call — no regex fallback.
                if category == "bank_transaction" and (amount == 0 or not vendor):
                    logger.info("Missing fields after classify, retrying with extraction prompt...")
                    retry_body = _normalize_table_body(get_email_body(msg, 3000))
                    retry_prompt = EXTRACTION_RETRY_PROMPT.format(
                        sender=effective_sender[:200],
                        subject=subject[:200],
                        body=retry_body[:3000],
                    )
                    retry_response = llm_client.generate(retry_prompt)
                    retry_data = parse_json_response(retry_response)

                    retry_amount = 0
                    if amount == 0:
                        try:
                            retry_amount = float(retry_data.get("amount", 0) or 0)
                        except (ValueError, TypeError):
                            retry_amount = 0
                        if retry_amount > 0:
                            amount = retry_amount
                            logger.info(f"LLM retry found amount: ${amount}")

                    retry_vendor = ""
                    if not vendor:
                        retry_vendor = retry_data.get("vendor", "") or ""
                        if retry_vendor:
                            vendor = retry_vendor
                            logger.info(f"LLM retry found vendor: {vendor}")

                    # Fill in any other missing fields from the retry
                    if not data.get("date") and retry_data.get("date"):
                        data["date"] = retry_data["date"]
                    if data.get("card_last4", "0000") == "0000" and retry_data.get("card_last4"):
                        data["card_last4"] = retry_data["card_last4"]

                    # Persist as a new example so this pattern is recognised next time
                    # without needing a retry call at all.
                    if amount > 0 and vendor:
                        snippet = f"{subject} — {body[:120].strip()}"
                        _save_example(
                            snippet=snippet,
                            description=f"Auto-learned: {vendor} ${amount} via retry",
                            result={
                                "category": "bank_transaction",
                                "action": "generate",
                                "amount": amount,
                                "vendor": vendor,
                            },
                        )

                # Ensure marketing emails get read action (mark as read, not archive)
                if category == "marketing" and action != "read":
                    logger.info(f"Overriding action: {action} -> read for marketing email")
                    action = "read"

                if not action:
                    action_map = {
                        "bank_transaction": "generate",
                        "vendor_receipt": "download",
                        "marketing": "read",
                        "personal": "keep",
                    }
                    action = action_map.get(category, "read")

                classified.append({
                    "id": msg["id"],
                    "msg": msg,
                    "has_attachment": has_att,
                    "importance": "important" if amount > 0 or category in ["bank_transaction", "personal"] else False,
                    "category": category,
                    "action": action,
                    "vendor": vendor,
                    "amount": amount,
                    "date": data.get("date", ""),
                    "card_last4": str(data.get("card_last4", "0000")),
                    "reason": data.get("reason", ""),
                })

                logger.info(f"📧 {msg['id'][:10]}... → category={category}, action={action}, amount=${amount:.2f}")

            except Exception as e:
                logger.error(f"Classify error: {e}")
                errors.append(str(e))
                classified.append({
                    "id": msg.get("id", ""),
                    "msg": msg,
                    "has_attachment": False,
                    "importance": "important",
                    "category": "other",
                    "action": "keep",
                    "vendor": "", "amount": 0, "date": "", "card_last4": "0000",
                    "reason": f"error: {e}",
                })

        return {"classified": classified, "errors": errors}

    return classify_email