# ai_agent/gmail/classify.py
"""
Email classification node.

Pipeline per email
──────────────────
1. preprocessor.preprocess_email()   — normalise / unwrap forwarded emails
2. structured_pattern_cache          — fast path: known sender pattern → skip LLM
3. LLM classification                — general taxonomy prompt + few-shot dataset
4. Action mapping                    — requires_action + categories → action string
5. Pattern learning                  — teach cache from LLM result for next time
"""

import json
import logging
from typing import Dict

from .state import GmailState
from .helpers import (
    get_header, get_email_body, has_attachment,
    parse_json_response,
    _normalize_table_body,
    extract_vendor_from_description,
    extract_vendor_from_text,
    extract_amount_from_text,
)
from .preprocessor import preprocess_email
from .structured_pattern_cache import get_structured_cache

logger = logging.getLogger(__name__)

# ── Prompt ─────────────────────────────────────────────────────────────────────

_CLASSIFICATION_SYSTEM_PROMPT = """You are an email classification engine.

Classify the email into ONE primary category from this taxonomy:

PERSONAL: family, friends, relationships, invitations, events, travel_personal,
          photos_memories, hobbies, communities, newsletters_personal

WORK: work_general, meetings, tasks, project_updates, hr, recruiting,
      payroll, legal, internal_announcements

FINANCE: billing, invoices, receipts, taxes, banking, investments,
         insurance, subscriptions, payment_reminders

SHOPPING: orders, shipping, returns, promotions, coupons, product_updates

SUPPORT: customer_support, technical_support, complaints, refund_requests, account_help

SALES_MARKETING: sales, lead_generation, cold_outreach, partnerships,
                 affiliate_marketing, upsell, newsletters_business

ACCOUNT_SECURITY: verification_codes, password_reset, login_alerts,
                  security_alerts, privacy_updates

SOCIAL_MEDIA: social_notifications, comments_replies, mentions,
              content_updates, streaming_updates

EDUCATION: school, courses, assignments, certifications, webinars, research

TRAVEL: flight, hotel, itinerary, ride_sharing, booking_confirmations, visa_passport

HEALTH: appointments, prescriptions, lab_results, fitness, wellness

GOVERNMENT_LEGAL: government, taxes_government, court, licenses, immigration

AUTOMATED: alerts, reports, monitoring, system_notifications, backups

SPAM_ABUSE: spam, phishing, scams, malware, advertisements_unwanted

OTHER: unknown, uncategorized

Return ONLY valid JSON with this exact structure:
{
  "primary_category": "CATEGORY_NAME",
  "subcategory": "subcategory_name",
  "priority": "high|medium|low",
  "requires_action": true or false,
  "reason": "one sentence explanation",
  "amount": 0.00,
  "vendor": "",
  "date": "",
  "card_last4": ""
}

requires_action=true  → email needs human attention (reply, payment, decision, security alert)
requires_action=false → informational only (newsletter, notification, order confirmation,
                        trade confirmation, shipping update, receipt, marketing)

amount/vendor/date/card_last4 — ONLY fill these in if primary_category is FINANCE
AND the email represents an actual money movement (purchase, charge, payment,
withdrawal, e-transfer). Leave them as 0.00 / "" for anything else, including
trade confirmations, statements, and informational finance emails.
  amount: the dollar amount of the transaction, as a number, no currency symbol
  vendor: merchant or payee name
  date: transaction date in YYYY-MM-DD format if visible, else ""
  card_last4: last 4 digits of the card used, if visible, else ""
"""

# ── Few-shot examples ──────────────────────────────────────────────────────────

_FEW_SHOT_EXAMPLES = [
    {
        "email": {"subject": "Invoice #48291 is due", "from": "billing@adobe.com",
                  "body": "Your monthly subscription invoice is attached."},
        "output": {"primary_category": "FINANCE", "subcategory": "billing",
                   "priority": "medium", "requires_action": True,
                   "reason": "Invoice requires payment action."}
    },
    {
        "email": {"subject": "Your Amazon package has shipped", "from": "shipment-tracking@amazon.com",
                  "body": "Your order will arrive tomorrow."},
        "output": {"primary_category": "SHOPPING", "subcategory": "shipping",
                   "priority": "low", "requires_action": False,
                   "reason": "Informational shipping update, no action needed."}
    },
    {
        "email": {"subject": "Reset your password", "from": "security@github.com",
                  "body": "Click here to reset your password."},
        "output": {"primary_category": "ACCOUNT_SECURITY", "subcategory": "password_reset",
                   "priority": "high", "requires_action": True,
                   "reason": "Security action required immediately."}
    },
    {
        "email": {"subject": "Lunch this Saturday?", "from": "alex@gmail.com",
                  "body": "Want to grab sushi this weekend?"},
        "output": {"primary_category": "PERSONAL", "subcategory": "friends",
                   "priority": "low", "requires_action": True,
                   "reason": "Personal invitation requires a reply."}
    },
    {
        "email": {"subject": "You have a Zoom meeting tomorrow", "from": "no-reply@zoom.us",
                  "body": "Team sync scheduled at 10:00 AM."},
        "output": {"primary_category": "WORK", "subcategory": "meetings",
                   "priority": "medium", "requires_action": True,
                   "reason": "Meeting reminder requires attendance."}
    },
    {
        "email": {"subject": "🔥 Earn $10,000 per week from home", "from": "fastcash@randomsite.biz",
                  "body": "Limited time opportunity. Click now."},
        "output": {"primary_category": "SPAM_ABUSE", "subcategory": "spam",
                   "priority": "low", "requires_action": False,
                   "reason": "Spam/scam email, no action needed."}
    },
    {
        "email": {"subject": "Suspicious login attempt detected", "from": "security@paypal.com",
                  "body": "We detected a login from a new device."},
        "output": {"primary_category": "ACCOUNT_SECURITY", "subcategory": "login_alerts",
                   "priority": "high", "requires_action": True,
                   "reason": "Security alert requires immediate review."}
    },
    {
        "email": {"subject": "Your hotel booking confirmation", "from": "booking@marriott.com",
                  "body": "Reservation confirmed for June 24."},
        "output": {"primary_category": "TRAVEL", "subcategory": "booking_confirmations",
                   "priority": "medium", "requires_action": False,
                   "reason": "Booking confirmation, informational only."}
    },
    {
        "email": {"subject": "Weekly AI newsletter", "from": "newsletter@techdaily.ai",
                  "body": "Top AI news for this week."},
        "output": {"primary_category": "PERSONAL", "subcategory": "newsletters_personal",
                   "priority": "low", "requires_action": False,
                   "reason": "Newsletter, no action required."}
    },
    {
        "email": {"subject": "50% OFF Summer Sale Ends Tonight", "from": "promo@nike.com",
                  "body": "Huge discounts available now."},
        "output": {"primary_category": "SHOPPING", "subcategory": "promotions",
                   "priority": "low", "requires_action": False,
                   "reason": "Promotional email, no action needed."}
    },
    {
        "email": {"subject": "Your flight has been delayed", "from": "alerts@delta.com",
                  "body": "Departure moved to 8:45 PM."},
        "output": {"primary_category": "TRAVEL", "subcategory": "flight",
                   "priority": "high", "requires_action": True,
                   "reason": "Flight change requires rebooking or plan adjustment."}
    },

    # Trade confirmation — informational, no action needed
    {
        "email": {"subject": "Order filled: MSFT Buy",
                  "from": "notifications@broker.com",
                  "body": ("Dear customer, your order has been filled. "
                           "Symbol: MICROSOFT CORP CDR. Operation: Buy. "
                           "Executed quantity: 369. Price: $27.13. Status: Executed.")},
        "output": {"primary_category": "FINANCE", "subcategory": "investments",
                   "priority": "low", "requires_action": False,
                   "reason": "Trade confirmation is informational; order already executed, no action needed."}
    },
    # Order confirmation — informational
    {
        "email": {"subject": "Your order #12345 is confirmed", "from": "orders@shopify.com",
                  "body": "Thank you for your order. Your items will ship within 2 business days."},
        "output": {"primary_category": "SHOPPING", "subcategory": "orders",
                   "priority": "low", "requires_action": False,
                   "reason": "Order confirmation is informational, no action needed."}
    },
    # Purchase alert — should extract amount/vendor/date/card for receipt generation
    {
        "email": {"subject": "Co-op purchase alert",
                  "from": "alerts@rbc.com",
                  "body": ("Your RBC card ending in 4821 was used for a purchase of "
                           "$45.20 at CO-OP on 2026-06-19. If you did not authorize "
                           "this transaction, contact us immediately.")},
        "output": {"primary_category": "FINANCE", "subcategory": "banking",
                   "priority": "low", "requires_action": False,
                   "reason": "Purchase alert is informational; extract for expense tracking.",
                   "amount": 45.20, "vendor": "Co-op", "date": "2026-06-19", "card_last4": "4821"}
    },
]

# ── Action mapping rules ───────────────────────────────────────────────────────

# These categories always get marked read regardless of requires_action
_ALWAYS_READ_CATEGORIES = {
    "SPAM_ABUSE", "SALES_MARKETING", "AUTOMATED", "SOCIAL_MEDIA",
}

# These FINANCE subcategories are informational — mark read even though category is FINANCE
_FINANCE_READ_SUBCATEGORIES = {
    "investments", "receipts", "subscriptions",
}

# Initialize structured pattern cache (fast path for bank transactions)
_structured_cache = get_structured_cache()


# ── Helpers ────────────────────────────────────────────────────────────────────

def _build_classification_prompt(sender: str, subject: str, body: str) -> str:
    """Build the few-shot classification prompt."""
    examples_text = ""
    for ex in _FEW_SHOT_EXAMPLES:
        e = ex["email"]
        o = ex["output"]
        examples_text += (
            f'Email: From={e["from"]} Subject="{e["subject"]}" Body="{e["body"][:120]}"\n'
            f'Output: {json.dumps(o)}\n\n'
        )
    return (
        f"{_CLASSIFICATION_SYSTEM_PROMPT}\n\n"
        f"Examples:\n{examples_text}"
        f"Now classify this email:\n"
        f"From: {sender[:200]}\n"
        f"Subject: {subject[:200]}\n"
        f"Body: {body[:1500]}\n\n"
        f"Output:"
    )


def _map_to_action(primary_category: str, subcategory: str,
                   requires_action: bool, amount: float = 0) -> str:
    """
    Map LLM output to pipeline action string.

    Actions:
      generate  — create expense receipt (bank transaction with amount)
      download  — download attachment receipt
      read      — mark as read (not important)
      keep      — keep unread (needs human attention)
    """
    # Bank transaction with extracted amount → expense pipeline
    if amount > 0 and primary_category == "FINANCE":
        return "generate"

    # Always-read categories
    if primary_category in _ALWAYS_READ_CATEGORIES:
        return "read"

    # Informational FINANCE subcategories (trade confirms, receipts, etc.)
    if primary_category == "FINANCE" and subcategory in _FINANCE_READ_SUBCATEGORIES:
        return "read"

    # Trust LLM for everything else
    return "keep" if requires_action else "read"


# ── Node factory ───────────────────────────────────────────────────────────────

def create_classify_node(llm_client):
    """Create the classification node for the Gmail processing graph."""

    def classify_email(state: GmailState) -> Dict:
        logger.info("gmail.classify › classifying emails")
        classified = []
        errors = []

        for msg in state.get("raw_messages", []):
            try:
                # ── Raw fields from Gmail ────────────────────────────────────
                raw_sender  = get_header(msg, "From")
                raw_subject = get_header(msg, "Subject")
                raw_body    = get_email_body(msg, 2000)
                has_att     = has_attachment(msg)

                # ── STEP 1: Pre-process (unwrap forwarded emails) ────────────
                email_data = preprocess_email(
                    msg=msg,
                    raw_subject=raw_subject,
                    raw_sender=raw_sender,
                    raw_body=_normalize_table_body(raw_body),
                )

                sender  = email_data["sender"]
                subject = email_data["subject"]
                body    = email_data["body"]
                is_fwd  = email_data["is_forwarded"]

                if is_fwd:
                    logger.info(
                        f"📨 Forwarded resolved: "
                        f"{email_data['original_sender'][:40]} → {sender[:40]}"
                    )

                # ── STEP 2: Structured pattern cache (fast path) ─────────────
                pattern, extraction = _structured_cache.get_pattern_with_fallback(
                    sender, subject, body
                )

                if pattern and extraction.success and extraction.amount > 0:
                    logger.info(
                        f"📐 Pattern cache hit: "
                        f"vendor={extraction.vendor} amount=${extraction.amount}"
                    )
                    classified.append({
                        "id":               msg["id"],
                        "msg":              msg,
                        "has_attachment":   has_att,
                        "is_forwarded":     is_fwd,
                        "importance":       "important",
                        "category":         "bank_transaction",
                        "primary_category": "FINANCE",
                        "subcategory":      "banking",
                        "action":           "generate",
                        "vendor":           extraction.vendor,
                        "amount":           extraction.amount,
                        "date":             extraction.date,
                        "card_last4":       extraction.card_last4,
                        "description":      f"{extraction.vendor} ${extraction.amount:.2f}" if extraction.vendor else f"${extraction.amount:.2f}",
                        "requires_action":  True,
                        "priority":         "medium",
                        "reason":           "structured_pattern_hit",
                    })
                    continue

                if pattern and not extraction.success:
                    logger.info(f"📐 Pattern hit (no amount): {pattern.pattern_id}")
                    classified.append({
                        "id":               msg["id"],
                        "msg":              msg,
                        "has_attachment":   has_att,
                        "is_forwarded":     is_fwd,
                        "importance":       False,
                        "category":         "marketing",
                        "primary_category": "SALES_MARKETING",
                        "subcategory":      "newsletters_business",
                        "action":           "read",
                        "vendor":           "", "amount": 0.0, "date": "",
                        "card_last4":       "0000", "description": "",
                        "requires_action":  False,
                        "priority":         "low",
                        "reason":           "structured_pattern_no_amount",
                    })
                    continue

                # ── STEP 3: LLM classification (slow path) ───────────────────
                logger.info(f"🤖 LLM classifying: {sender[:50]} / {subject[:50]}")
                prompt   = _build_classification_prompt(sender, subject, body)
                response = llm_client.generate(prompt)
                data     = parse_json_response(response)

                primary_category = data.get("primary_category", "OTHER")
                subcategory      = data.get("subcategory", "uncategorized")
                priority         = data.get("priority", "low")
                requires_action  = bool(data.get("requires_action", False))
                llm_reason       = data.get("reason", "")

                # ── Amount/vendor/date/card extraction (FINANCE only) ────────
                # The LLM is asked for these directly in the same call (see
                # _CLASSIFICATION_SYSTEM_PROMPT) — no second round-trip needed.
                # If the LLM returns nothing usable, fall back to regex as a
                # safety net so a first-contact bank sender can still produce
                # action="generate" instead of silently falling through to
                # "read" forever.
                amount      = 0.0
                vendor      = ""
                date        = ""
                card_last4  = "0000"
                description = ""

                if primary_category == "FINANCE":
                    try:
                        amount = float(data.get("amount", 0) or 0)
                    except (ValueError, TypeError):
                        amount = 0.0

                    vendor     = str(data.get("vendor", "") or "").strip()
                    date       = str(data.get("date", "") or "").strip()
                    card_last4 = str(data.get("card_last4", "") or "").strip() or "0000"

                    # Regex fallback if the LLM didn't fill in amount/vendor
                    if amount <= 0:
                        amount = extract_amount_from_text(body)
                        if amount > 0:
                            logger.info(f"💰 Regex fallback extracted amount: ${amount}")

                    if not vendor:
                        vendor = (
                            extract_vendor_from_description(body)
                            or extract_vendor_from_text(body)
                        )

                    description = f"{vendor} — {subject}" if vendor else subject

                action       = _map_to_action(primary_category, subcategory, requires_action, amount)
                is_important = action in ("generate", "keep")

                # ── STEP 4: Learn pattern for next time ──────────────────────
                # Only learn REAL regex patterns when we actually have an
                # amount + vendor pair to anchor on. Learning empty patterns
                # (as before) meant the structured cache never improved past
                # "this sender exists" — it never sped up extraction.
                if amount > 0 and vendor:
                    amount_pattern = _create_amount_pattern(body, amount)
                    vendor_pattern = _create_vendor_pattern(body, vendor)
                else:
                    amount_pattern = ""
                    vendor_pattern = ""

                _structured_cache.learn_pattern(
                    sender=sender, subject=subject, body=body,
                    amount_pattern=amount_pattern, vendor_pattern=vendor_pattern,
                )

                classified.append({
                    "id":               msg["id"],
                    "msg":              msg,
                    "has_attachment":   has_att,
                    "is_forwarded":     is_fwd,
                    "importance":       "important" if is_important else False,
                    "category":         primary_category.lower(),
                    "primary_category": primary_category,
                    "subcategory":      subcategory,
                    "action":           action,
                    "vendor":           vendor,
                    "amount":           amount,
                    "date":             date,
                    "card_last4":       card_last4,
                    "description":      description,
                    "requires_action":  requires_action,
                    "priority":         priority,
                    "reason":           f"llm: {llm_reason}",
                })

                logger.info(
                    f"📧 {msg['id'][:10]}… → {primary_category}/{subcategory} "
                    f"requires_action={requires_action} action={action}"
                )

            except Exception as e:
                logger.error(f"Classify error {msg.get('id','?')[:10]}: {e}", exc_info=True)
                errors.append(str(e))
                classified.append({
                    "id":               msg.get("id", ""),
                    "msg":              msg,
                    "has_attachment":   False,
                    "is_forwarded":     False,
                    "importance":       "important",
                    "category":         "other",
                    "primary_category": "OTHER",
                    "subcategory":      "uncategorized",
                    "action":           "keep",
                    "vendor":           "", "amount": 0, "date": "",
                    "card_last4":       "0000", "description": "",
                    "requires_action":  True,
                    "priority":         "low",
                    "reason":           f"error: {e}",
                })

        stats = _structured_cache.get_stats()
        logger.info(
            f"📊 Cache: {stats.get('total_patterns', 0)} patterns | "
            f"hits={sum(1 for c in classified if 'pattern' in c.get('reason',''))} "
            f"llm={sum(1 for c in classified if 'llm' in c.get('reason',''))}"
        )
        return {"classified": classified, "errors": errors}

    return classify_email


# ── Pattern-builder helpers ──────────────────────────────────────────────────
#
# Given a body where we already know the correct amount/vendor (because the
# LLM or a human extracted them this time), derive a regex that will find the
# same field in future emails from this sender without needing the LLM again.
# This is what makes the structured pattern cache actually speed things up
# over time, rather than just remembering "this sender exists".

def _create_amount_pattern(body: str, amount: float) -> str:
    """Build a regex to find this amount in future emails from this sender."""
    amount_str = f"{amount:.2f}"
    if amount_str in body:
        idx = body.find(amount_str)
        context = body[max(0, idx - 40):min(len(body), idx + 40)]
        if "Purchase Amount:" in context:
            return r'Purchase Amount:\s*\$?(\d+\.\d{2})'
        elif "charged" in context.lower():
            return r'charged\s*\$?(\d+\.\d{2})'
        elif "Total:" in context:
            return r'Total:\s*\$?(\d+\.\d{2})'
        elif "purchase of" in context.lower():
            return r'purchase of\s*\$?(\d+\.\d{2})'
    return r'\$\s*(\d+\.\d{2})'


def _create_vendor_pattern(body: str, vendor: str) -> str:
    """Build a regex to find this vendor in future emails from this sender."""
    if vendor and vendor in body:
        idx = body.find(vendor)
        context = body[max(0, idx - 50):min(len(body), idx + 30)]
        if "Transaction Description:" in context:
            return r'Transaction Description:\s*(.+?)(?:\n|$)'
        elif "Merchant:" in context:
            return r'Merchant:\s*(.+?)(?:\n|$)'
        elif "at " in context.lower():
            return r'at\s+([A-Z][A-Za-z0-9\-\& ]+?)(?:\s+on\s|\.|$)'
        elif "towards" in context.lower():
            return r'towards\s+(.+?)(?:\.|\n|$)'
    return r''
