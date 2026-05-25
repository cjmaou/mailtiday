# ai_agent/agents/gmail_unified_agent.py - Fixed version

import base64
import json
import logging
import re  # IMPORT RE AT THE TOP
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, TypedDict

from langgraph.graph import END, StateGraph
# Add to gmail_unified_agent.py imports
from .bank_registry import get_bank_handler



logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

class GmailState(TypedDict):
    max_results: int
    raw_messages: List[Dict]
    classified: List[Dict]
    receipt_paths: List[str]
    generated_receipts: List[Dict]
    expenses_result: Dict[str, Any]
    marked_read_count: int
    kept_unread_count: int
    errors: List[str]


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def _get_header(msg: Dict, name: str) -> str:
    for h in msg.get("payload", {}).get("headers", []):
        if h.get("name", "").lower() == name.lower():
            return h.get("value", "")
    return ""


def _get_email_body(msg: Dict, max_chars: int = 1500) -> str:
    """Extract plain-text body from Gmail message, walking nested multipart trees."""

    # Invisible/zero-width unicode characters that clog HTML email text parts
    _STRIP_CHARS = re.compile(
        r'[­​‌‍ ⁠ ﻿͏͏]+', re.UNICODE
    )

    def _walk_parts(parts) -> str:
        """Recursively collect all text/plain content from a parts tree."""
        collected = []
        for part in parts:
            mime = part.get("mimeType", "")
            if mime == "text/plain":
                raw = part.get("body", {}).get("data", "")
                if raw:
                    text = base64.urlsafe_b64decode(raw).decode("utf-8", errors="ignore")
                    text = _STRIP_CHARS.sub(" ", text).strip()
                    if text:
                        collected.append(text)
            elif mime.startswith("multipart/") and "parts" in part:
                sub = _walk_parts(part["parts"])
                if sub:
                    collected.append(sub)
        return "\n".join(collected)

    body = ""
    try:
        payload = msg.get("payload", {})
        if "parts" in payload:
            body = _walk_parts(payload["parts"])
        elif "body" in payload and "data" in payload["body"]:
            raw = payload["body"]["data"]
            body = base64.urlsafe_b64decode(raw).decode("utf-8", errors="ignore")
            body = _STRIP_CHARS.sub(" ", body).strip()
    except Exception as e:
        logger.warning(f"Error extracting body: {e}")
    return body[:max_chars]


def _has_attachment(msg: Dict) -> bool:
    """Detect if email has PDF/image attachments."""
    RECEIPT_MIMES = {"application/pdf", "image/jpeg", "image/png", "image/jpg"}

    def _walk(parts):
        for part in parts:
            if part.get("mimeType") in RECEIPT_MIMES:
                if part.get("body", {}).get("attachmentId"):
                    return True
            if part.get("parts") and _walk(part.get("parts")):
                return True
        return False

    parts = msg.get("payload", {}).get("parts", [])
    return _walk(parts)


def _download_attachments(service, msg: Dict, dest_dir: Path) -> List[str]:
    """Download all PDF/image attachments."""
    paths = []
    msg_id = msg["id"]

    def _walk(parts):
        for part in parts:
            if part.get("parts"):
                _walk(part.get("parts"))
                continue
            mime = part.get("mimeType", "")
            if mime not in ("application/pdf", "image/jpeg", "image/png", "image/jpg"):
                continue
            att_id = part.get("body", {}).get("attachmentId")
            if not att_id:
                continue
            try:
                att = service.users().messages().attachments().get(
                    userId="me", messageId=msg_id, id=att_id
                ).execute()
                data = base64.urlsafe_b64decode(att["data"])
                ext = mime.split("/")[-1].replace("jpeg", "jpg")
                fname = f"{msg_id[:16]}_{att_id[:8]}.{ext}"
                out = dest_dir / fname
                out.write_bytes(data)
                paths.append(str(out))
                logger.info(f"Downloaded: {out.name}")
            except Exception as e:
                logger.error(f"Download failed: {e}")

    _walk(msg.get("payload", {}).get("parts", []))
    return paths


def _parse_json(text: str) -> dict:
    clean = re.sub(r"```(?:json)?|```", "", text).strip()
    try:
        return json.loads(clean)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", clean, re.DOTALL)
        if m:
            try:
                return json.loads(m.group())
            except json.JSONDecodeError:
                pass
    return {}


def _extract_forwarded_sender(body: str) -> str:
    """Extract the original sender from a forwarded email body.
    1. Strict: 'From:' immediately after a forwarded-message marker line.
    2. Loose: 'From:' at the start of any line containing an email address
       (catches plain-forwarded emails that omit the marker but include headers).
    Ignores signature/footer lines that lack an @ address.
    """
    # Strict: preceded by a forward-marker line
    match = re.search(
        r'(?:[-]{3,}\s*(?:forwarded|original)\s+message\s*[-]{3,}|^>+)\s*\nFrom:\s*(.+)',
        body, re.IGNORECASE | re.MULTILINE
    )
    if match:
        return match.group(1).strip()
    # Loose: any line starting with 'From:' that contains an email address
    match = re.search(r'^From:\s*(.+@.+)', body, re.IGNORECASE | re.MULTILINE)
    return match.group(1).strip() if match else ""


def _extract_amount_from_text(text: str) -> float:
    """Extract dollar amount from text using regex."""
    if not text:
        return 0.0
    
    patterns = [
        r'\$\s*(\d+\.\d{2})',
        r'purchase of [\$]?\s*(\d+\.\d{2})',
        r'amount: [\$]?\s*(\d+\.\d{2})',
        r'total: [\$]?\s*(\d+\.\d{2})',
        r'charged [\$]?\s*(\d+\.\d{2})',
        r'(\d+\.\d{2})\s*USD',
        r'(\d+\.\d{2})\s*CAD',
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return float(match.group(1))
    return 0.0


# ---------------------------------------------------------------------------
# Node: fetch_emails
# ---------------------------------------------------------------------------

def _make_fetch_node(gmail_agent):
    def fetch_emails(state: GmailState) -> Dict:
        logger.info("unified_gmail › fetch_emails")
        if not gmail_agent or not gmail_agent.service:
            return {"raw_messages": [], "errors": ["Gmail service not authenticated"]}

        messages = []
        try:
            results = gmail_agent.service.users().messages().list(
                userId="me",
                labelIds=["INBOX"],
                q="is:unread",
                maxResults=state.get("max_results", 50),
            ).execute()

            for ref in results.get("messages", []):
                try:
                    msg = gmail_agent.service.users().messages().get(
                        userId="me", id=ref["id"]
                    ).execute()
                    messages.append(msg)
                except Exception as e:
                    logger.error(f"Fetch msg error: {e}")
        except Exception as e:
            logger.error(f"Fetch error: {e}")
            return {"raw_messages": [], "errors": [str(e)]}

        logger.info(f"Fetched {len(messages)} unread emails")
        return {"raw_messages": messages}

    return fetch_emails


# ---------------------------------------------------------------------------
# Node: classify (LLM decides everything)
# ---------------------------------------------------------------------------
def _make_classify_node(llm_client):
    def classify_email(state: GmailState) -> Dict:
        logger.info("unified_gmail › classify (LLM)")
        classified = []
        errors = []

        for msg in state.get("raw_messages", []):
            try:
                sender = _get_header(msg, "From")
                subject = _get_header(msg, "Subject")
                body = _get_email_body(msg, 1500)
                has_attachment = _has_attachment(msg)

                # For forwarded emails, surface the original sender for better classification
                forwarded_sender = _extract_forwarded_sender(body)
                effective_sender = forwarded_sender if forwarded_sender else sender

                prompt = f"""Analyze this email and extract financial information. Return ONLY valid JSON.

From: {effective_sender}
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
- category: "bank_transaction" for credit card alerts, "vendor_receipt" for emails with attachments, "newsletter" for promos, "personal" for real people
- action: "generate" for bank_transaction, "download" for vendor_receipt, "archive" for newsletters, "keep" for personal
- amount: Extract the dollar amount (e.g., $271.42 → 271.42)
- vendor: Store name (e.g., "WINE & BEYOND SIGNAL", "Amazon", "Starbucks")

EXAMPLES:
1. "purchase of $271.42 was made towards WINE & BEYOND SIGNAL" → {{"category": "bank_transaction", "action": "generate", "amount": 271.42, "vendor": "WINE & BEYOND SIGNAL"}}
2. "Your Amazon receipt" with attachment → {{"category": "vendor_receipt", "action": "download", "vendor": "Amazon"}}
3. "50% off sale" → {{"category": "newsletter", "action": "archive"}}

Return ONLY the JSON object."""
                
                response = llm_client.generate(prompt)
                logger.info(f"LLM response: {response[:300]}")
                data = _parse_json(response)
                
                # Extract amount
                amount = data.get("amount", 0)
                try:
                    amount = float(amount)
                except (ValueError, TypeError):
                    amount = 0
                
                # If amount is 0, try regex fallback
                if amount == 0 and body:
                    amount = _extract_amount_from_text(body)
                    if amount > 0:
                        logger.info(f"💰 Found amount via regex: ${amount}")
                
                # Determine action based on category if not set
                category = data.get("category", "other")
                action = data.get("action", "")
                if not action:
                    if category == "bank_transaction":
                        action = "generate"
                    elif category == "vendor_receipt":
                        action = "download"
                    elif category == "newsletter":
                        action = "archive"
                    elif category == "personal":
                        action = "keep"
                    else:
                        action = "archive"
                
                vendor = data.get("vendor", "")
                if not vendor and amount > 0:
                    # Try to extract vendor from body
                    import re
                    vendor_match = re.search(r'towards\s+(.+?)(?:\.|$)', body, re.IGNORECASE)
                    if vendor_match:
                        vendor = vendor_match.group(1).strip()
                        logger.info(f"💰 Found vendor via regex: {vendor}")
                
                classified.append({
                    "id": msg["id"],
                    "msg": msg,
                    "has_attachment": has_attachment,
                    "importance": "important" if amount > 0 or category in ["bank_transaction", "personal"] else False,
                    "category": category,
                    "action": action,
                    "vendor": vendor,
                    "amount": amount,
                    "date": data.get("date", ""),
                    "card_last4": str(data.get("card_last4", "0000")),
                    "reason": data.get("reason", ""),
                })
                
                logger.info(f"📧 {msg['id'][:10]}... → category={category}, action={action}, amount=${amount}, vendor={vendor}")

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
                    "vendor": "", "amount": 0, "date": "", "card_last4": "0000", "reason": f"error: {e}",
                })

        return {"classified": classified, "errors": errors}

    return classify_email


# ---------------------------------------------------------------------------
# Node: download (for vendor_receipt)
# ---------------------------------------------------------------------------

def _make_download_node(gmail_agent, settings):
    receipts_dir = Path(settings.receipts_dir)
    receipts_dir.mkdir(parents=True, exist_ok=True)

    def download_receipts(state: GmailState) -> Dict:
        logger.info("unified_gmail › download")
        paths = []
        
        for item in state.get("classified", []):
            if item.get("action") != "download":
                continue
            if not item.get("has_attachment"):
                continue
                
            downloaded = _download_attachments(gmail_agent.service, item["msg"], receipts_dir)
            paths.extend(downloaded)
            
            # Mark as read after download
            try:
                gmail_agent.service.users().messages().modify(
                    userId="me", id=item["id"], body={"removeLabelIds": ["UNREAD"]}
                ).execute()
            except Exception as e:
                logger.error(f"Failed to mark read: {e}")

        logger.info(f"Downloaded {len(paths)} attachments")
        return {"receipt_paths": paths}

    return download_receipts


# ---------------------------------------------------------------------------
# Node: generate (for bank_transaction)
# ---------------------------------------------------------------------------
def _make_generate_node(settings, gmail_agent, llm_client):
    receipts_dir = Path(settings.receipts_dir)
    receipts_dir.mkdir(parents=True, exist_ok=True)

    def generate_receipts(state: GmailState) -> Dict:
        logger.info("unified_gmail › generate")
        generated = []
        # Start from download's paths (already reset to [] by download node this run)
        paths = list(state.get("receipt_paths", []))

        for item in state.get("classified", []):
            if item.get("action") != "generate":
                continue
                
            # Get email content
            msg = item.get("msg", {})
            sender = _get_header(msg, "From")
            subject = _get_header(msg, "Subject")
            body = _get_email_body(msg, 4000)
            
            # Use modular bank handler; fall back to sender found inside body (forwarded emails)
            bank_handler = get_bank_handler(sender, subject, body)
            if not bank_handler:
                forwarded_sender = _extract_forwarded_sender(body)
                if forwarded_sender:
                    bank_handler = get_bank_handler(forwarded_sender, subject, body)
                    if bank_handler:
                        logger.info(f"Matched bank handler via forwarded sender: {forwarded_sender}")

            if bank_handler:
                # Give handler a chance to extract via targeted LLM prompt first
                extracted = bank_handler.llm_extract(sender, subject, body, llm_client)
                if not extracted:
                    extracted = bank_handler.extract_transaction(sender, subject, body)
                logger.info(f"Using {bank_handler.bank_name} handler: {extracted}")
                bank_code = bank_handler.get_bank_code()
            else:
                # Fallback to LLM extraction
                logger.info("No specific bank handler, using fallback")
                extracted = {
                    "vendor": item.get("vendor", "Unknown"),
                    "amount": item.get("amount", 0),
                    "date": item.get("date", datetime.now().strftime("%Y-%m-%d")),
                    "card_last4": item.get("card_last4", "0000")
                }
                bank_code = "BANK"
            
            vendor = extracted.get("vendor", "Unknown")
            amount = extracted.get("amount", item.get("amount", 0))
            date = extracted.get("date", item.get("date", datetime.now().strftime("%Y-%m-%d")))
            card = extracted.get("card_last4", item.get("card_last4", "0000"))
            
            # If amount is still 0, try regex fallback
            if amount <= 0:
                amount = _extract_amount_from_text(body)
                if amount > 0:
                    logger.info(f"💰 Found amount via regex: ${amount}")
            
            if amount <= 0:
                logger.warning(f"No amount for transaction - marking as read without receipt")
                try:
                    gmail_agent.service.users().messages().modify(
                        userId="me", id=item["id"], body={"removeLabelIds": ["UNREAD"]}
                    ).execute()
                except Exception as e:
                    logger.error(f"Failed to mark read: {e}")
                continue
            
            # Clean vendor name for filename
            clean_vendor = re.sub(r'[^A-Za-z0-9]', '_', vendor)[:30] if vendor else "Transaction"
            clean_vendor = re.sub(r'_+', '_', clean_vendor).strip('_')
            
            # Format date as YYYYMMDD
            try:
                date_obj = datetime.strptime(date[:10], '%Y-%m-%d')
                date_str = date_obj.strftime('%Y%m%d')
            except (ValueError, TypeError):
                date_str = datetime.now().strftime('%Y%m%d')
            
            # Create filename: <bank_code>-<vendor>_yyyymmdd.txt
            filename = f"{bank_code}-{clean_vendor}_{date_str}.txt"
            filename = re.sub(r'_{2,}', '_', filename)
            filename = re.sub(r'-{2,}', '-', filename)
            filepath = receipts_dir / filename
            
            # Avoid duplicate filenames
            counter = 1
            while filepath.exists():
                filename = f"{bank_code}-{clean_vendor}_{date_str}_{counter}.txt"
                filepath = receipts_dir / filename
                counter += 1
            
            # Create receipt content
            content = f"""BANK TRANSACTION RECEIPT
{'=' * 60}
Bank: {bank_code}
Vendor: {vendor}
Date: {date}
Amount: ${amount:.2f}
Card: ****{card if card != '0000' else '****'}
Handler: {bank_handler.bank_name if bank_handler else 'Fallback'}
Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

Transaction: Purchase of ${amount:.2f} at {vendor}
{'=' * 60}
"""
            filepath.write_text(content)
            generated.append({"vendor": vendor, "amount": amount, "path": str(filepath), "bank": bank_code})
            paths.append(str(filepath))
            logger.info(f"✅ Generated: {filename} (${amount:.2f}) - Bank: {bank_code}")
            
            # Mark as read after generation
            try:
                gmail_agent.service.users().messages().modify(
                    userId="me", id=item["id"], body={"removeLabelIds": ["UNREAD"]}
                ).execute()
                logger.info(f"📧 Marked email as read")
            except Exception as e:
                logger.error(f"Failed to mark read: {e}")

        return {"generated_receipts": generated, "receipt_paths": paths}

    return generate_receipts

# ---------------------------------------------------------------------------
# Node: process_receipts (expenses agent)
# ---------------------------------------------------------------------------

def _make_process_receipts_node(expenses_agent):
    def process_receipts(state: GmailState) -> Dict:
        paths = state.get("receipt_paths", [])
        if not paths:
            return {"expenses_result": {"status": "no_receipts"}}

        logger.info(f"unified_gmail › process_receipts ({len(paths)} files)")
        try:
            result = expenses_agent.process_receipts()
            logger.info(f"Expenses: {result.get('successful', 0)} added, total ${result.get('total_amount', 0):.2f}")
            return {"expenses_result": result}
        except Exception as e:
            logger.error(f"Process error: {e}")
            return {"expenses_result": {"status": "error", "message": str(e)}}

    return process_receipts


# ---------------------------------------------------------------------------
# Node: archive (for newsletters/notifications)
# ---------------------------------------------------------------------------

def _make_archive_node(gmail_agent):
    def archive_emails(state: GmailState) -> Dict:
        logger.info("unified_gmail › archive")
        count = 0
        
        for item in state.get("classified", []):
            if item.get("action") != "archive":
                continue
            try:
                gmail_agent.service.users().messages().modify(
                    userId="me", id=item["id"], body={"removeLabelIds": ["UNREAD"]}
                ).execute()
                count += 1
            except Exception as e:
                logger.error(f"Archive failed: {e}")

        logger.info(f"Archived {count} emails")
        return {"marked_read_count": count}

    return archive_emails


# ---------------------------------------------------------------------------
# Node: keep (for personal emails)
# ---------------------------------------------------------------------------

def _make_keep_node():
    def keep_emails(state: GmailState) -> Dict:
        count = sum(1 for c in state.get("classified", []) if c.get("action") == "keep")
        logger.info(f"Kept {count} emails unread")
        return {"kept_unread_count": count}

    return keep_emails


# ---------------------------------------------------------------------------
# Node: collect
# ---------------------------------------------------------------------------

def _collect_results(state: GmailState) -> Dict:
    classified = state.get("classified", [])
    expenses = state.get("expenses_result", {})
    receipt_paths = state.get("receipt_paths", [])
    
    download_count = sum(1 for c in classified if c.get("action") == "download")
    generate_count = sum(1 for c in classified if c.get("action") == "generate")
    archive_count = sum(1 for c in classified if c.get("action") == "archive")
    keep_count = sum(1 for c in classified if c.get("action") == "keep")
    
    result = {
        "status": "success",
        "scanned": len(classified),
        "receipts_saved": len(receipt_paths),
        "vendor_receipts": download_count,
        "bank_transactions": generate_count,
        "expenses_added": expenses.get("successful", 0) if expenses else 0,
        "expenses_total": expenses.get("total_amount", 0.0) if expenses else 0,
        "archived": archive_count,
        "kept": keep_count,
        "errors": state.get("errors", [])
    }
    
    logger.info(f"Collect results: {result}")
    return {"result": result}


# ---------------------------------------------------------------------------
# Build unified graph  (linear: all action nodes run every time)
# ---------------------------------------------------------------------------

def build_unified_gmail_graph(gmail_agent, expenses_agent, llm_client, settings):
    """Build the complete unified Gmail processing graph.
    All action nodes run sequentially after classify so mixed batches
    (e.g. a bank transaction + a newsletter in the same run) are each
    handled correctly instead of only one branch executing.
    """
    g = StateGraph(GmailState)

    g.add_node("fetch", _make_fetch_node(gmail_agent))
    g.add_node("classify", _make_classify_node(llm_client))
    g.add_node("download", _make_download_node(gmail_agent, settings))
    g.add_node("generate", _make_generate_node(settings, gmail_agent, llm_client))
    g.add_node("process", _make_process_receipts_node(expenses_agent))
    g.add_node("archive", _make_archive_node(gmail_agent))
    g.add_node("keep", _make_keep_node())
    g.add_node("collect", _collect_results)

    g.set_entry_point("fetch")
    # Linear pipeline: every node runs, each filters by its own action type
    g.add_edge("fetch", "classify")
    g.add_edge("classify", "download")
    g.add_edge("download", "generate")
    g.add_edge("generate", "process")
    g.add_edge("process", "archive")
    g.add_edge("archive", "keep")
    g.add_edge("keep", "collect")
    g.add_edge("collect", END)

    return g.compile()


# ---------------------------------------------------------------------------
# Wrapper class
# ---------------------------------------------------------------------------

class UnifiedGmailAgent:
    """Single agent for all Gmail processing."""

    def __init__(self, settings, gmail_agent, expenses_agent, llm_client):
        self.settings = settings
        self.gmail_agent = gmail_agent
        self.expenses_agent = expenses_agent
        self.llm_client = llm_client
        self._graph = build_unified_gmail_graph(gmail_agent, expenses_agent, llm_client, settings)
        self._lock = threading.Lock()
        logger.info("UnifiedGmailAgent ready")

    def run(self, max_results: int = 50) -> Dict[str, Any]:
        """Run complete Gmail processing."""
        if not self._lock.acquire(blocking=False):
            return {"status": "skipped", "reason": "already running"}

        try:
            if not self.gmail_agent or not self.gmail_agent.service:
                return {"status": "error", "message": "Gmail not authenticated"}

            logger.info("=" * 40)
            logger.info("UNIFIED GMAIL AGENT STARTED")
            logger.info("=" * 40)

            final_state = self._graph.invoke({"max_results": max_results})
            
            if isinstance(final_state, dict):
                result = final_state.get("result", {})
                if not result:
                    result = {
                        "status": "success",
                        "scanned": len(final_state.get("classified", [])),
                        "receipts_saved": len(final_state.get("receipt_paths", [])),
                        "expenses_total": final_state.get("expenses_result", {}).get("total_amount", 0),
                    }
                return result
            else:
                return {"status": "error", "message": "Invalid graph output", "scanned": 0}

        except Exception as e:
            logger.error(f"UnifiedGmail error: {e}", exc_info=True)
            return {"status": "error", "message": str(e), "scanned": 0}
        finally:
            self._lock.release()


__all__ = ["UnifiedGmailAgent", "build_unified_gmail_graph"]