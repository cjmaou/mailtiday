# ai_agent/agents/gmail_subgraph.py
#
# Drop-in replacement for the old GmailAgent.process_emails() call.
# The MasterAgent still holds a reference to a GmailAgent instance for
# authentication / low-level Gmail API access, but the processing logic
# now lives in this compiled LangGraph subgraph.
#
# Usage (from master_agent.py):
#
#   from agents.gmail_subgraph import build_gmail_subgraph
#   self.gmail_subgraph = build_gmail_subgraph(self.gmail_agent,
#                                               self.expenses_agent,
#                                               self.llm_client)
#
#   # in _handle_gmail():
#   result = self.gmail_subgraph.invoke({"max_results": 50})

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, TypedDict

from langgraph.graph import END, StateGraph

from agents.receipt_generator import generate_receipt
from agents.deduplicator import deduplicate_receipts

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Subgraph state
# ---------------------------------------------------------------------------

class GmailState(TypedDict):
    # inputs
    max_results: int

    # populated by fetch_emails
    raw_messages: List[Dict[str, Any]]

    # populated by classify_email (one entry per message)
    classified: List[Dict[str, Any]]

    # populated by download_attachment / generate_receipt
    receipt_paths: List[str]          # paths written to inputs/receipts/
    generated_receipts: List[Dict]    # metadata for bank-txn receipts

    # populated by deduplicate
    duplicate_pairs: List[Dict]       # {bank_id, vendor_id}

    # populated by mark_importance
    marked_read_count: int

    # populated by process_receipts node
    expenses_result: Dict[str, Any]

    # final summary
    errors: List[str]


# ---------------------------------------------------------------------------
# Node implementations
# ---------------------------------------------------------------------------

def _make_fetch_node(gmail_agent):
    def fetch_emails(state: GmailState) -> Dict:
        logger.info("gmail_subgraph › fetch_emails")
        errors = []
        messages = []
        try:
            if not gmail_agent.service:
                raise RuntimeError("Gmail service not authenticated")

            from googleapiclient.errors import HttpError
            results = gmail_agent.service.users().messages().list(
                userId="me",
                labelIds=["INBOX"],
                q="is:unread",
                maxResults=state.get("max_results", 50),
            ).execute()

            for msg_ref in results.get("messages", []):
                try:
                    msg = gmail_agent.service.users().messages().get(
                        userId="me", id=msg_ref["id"]
                    ).execute()
                    messages.append(msg)
                except HttpError as e:
                    logger.error(f"fetch msg {msg_ref['id']}: {e}")
                    errors.append(str(e))

        except Exception as e:
            logger.error(f"fetch_emails error: {e}")
            errors.append(str(e))

        logger.info(f"Fetched {len(messages)} messages")
        return {"raw_messages": messages, "errors": errors}

    return fetch_emails


def _has_attachment_in_payload(msg: dict) -> bool:
    """Detect attachments directly from Gmail API payload — no LLM needed."""
    RECEIPT_MIMES = {"application/pdf", "image/jpeg", "image/png", "image/jpg"}

    def _walk(parts):
        for part in parts:
            if part.get("mimeType") in RECEIPT_MIMES:
                att_id = part.get("body", {}).get("attachmentId")
                if att_id:
                    return True
            sub = part.get("parts")
            if sub and _walk(sub):
                return True
        return False

    parts = msg.get("payload", {}).get("parts", [])
    return _walk(parts)


def _make_classify_node(llm_client):
    def classify_email(state: GmailState) -> Dict:
        logger.info("gmail_subgraph › classify_email")
        classified = []
        errors = list(state.get("errors", []))

        for msg in state.get("raw_messages", []):
            try:
                headers = {}
                for h in msg.get("payload", {}).get("headers", []):
                    headers[h["name"]] = h["value"]

                subject = headers.get("Subject", "")
                sender  = headers.get("From", "")
                body    = gmail_agent_get_body(msg)

                # Detect attachments from payload — reliable, no LLM needed
                has_attachment = _has_attachment_in_payload(msg)

                prompt = f"""Analyse this email and return ONLY valid JSON, no markdown.

From: {sender}
Subject: {subject}
Body preview: {body[:600]}

Return exactly:
{{
  "is_important": true,
  "type": "vendor_receipt",
  "vendor": "",
  "amount": 0.00,
  "date": "",
  "card_last4": "0000",
  "reason": ""
}}

Rules:
- type: vendor_receipt | bank_transaction | newsletter | notification | personal | other
- is_important: false for newsletters, promotions, automated notifications, social media
- vendor/amount/date/card_last4: fill from email content when type is vendor_receipt or bank_transaction
- date format: YYYY-MM-DD
- ONLY return the JSON object, nothing else
"""
                response = llm_client.generate(prompt)
                logger.debug(f"LLM classify raw ({msg['id']}): {response[:300]}")
                data = _parse_json(response)

                item = {
                    "id":            msg["id"],
                    "msg":           msg,
                    "is_important":  bool(data.get("is_important", True)),
                    "type":          data.get("type", "other"),
                    "has_attachment": has_attachment,   # from payload, not LLM
                    "vendor":        data.get("vendor", ""),
                    "amount":        float(data.get("amount") or 0),
                    "date":          data.get("date", ""),
                    "card_last4":    str(data.get("card_last4") or "0000"),
                    "reason":        data.get("reason", ""),
                }
                classified.append(item)
                logger.info(
                    f"Email classified: type={item['type']}, "
                    f"important={item['is_important']}, "
                    f"vendor={item['vendor'] or '(unknown)'}, "
                    f"amount={item['amount']}, "
                    f"has_attachment={item['has_attachment']}"
                )

            except Exception as e:
                logger.error(f"classify msg {msg.get('id')}: {e}")
                errors.append(str(e))
                classified.append({
                    "id": msg.get("id", ""),
                    "msg": msg,
                    "is_important": True,
                    "type": "other",
                    "has_attachment": _has_attachment_in_payload(msg),
                    "vendor": "", "amount": 0.0, "date": "",
                    "card_last4": "0000", "reason": f"classification error: {e}",
                })

        logger.info(f"Classified {len(classified)} messages")
        return {"classified": classified, "errors": errors}

    return classify_email


def _make_download_node(gmail_agent, settings):
    """Download vendor receipt attachments to inputs/receipts/."""
    receipts_dir = Path(settings.receipts_dir)
    receipts_dir.mkdir(parents=True, exist_ok=True)
    service = gmail_agent.service   # captured once in closure

    def download_attachment(state: GmailState) -> Dict:
        logger.info("gmail_subgraph › download_attachment")
        receipt_paths = []
        errors = list(state.get("errors", []))

        if not service:
            errors.append("Gmail service not available for attachment download")
            return {"receipt_paths": receipt_paths, "errors": errors}

        for item in state.get("classified", []):
            if item["type"] not in ("vendor_receipt",) or not item["has_attachment"]:
                continue
            try:
                msg   = item["msg"]
                paths = _download_parts(service, msg, receipts_dir)
                receipt_paths.extend(paths)
                logger.info(f"Downloaded {len(paths)} attachment(s) for msg {item['id']}")
            except Exception as e:
                logger.error(f"download_attachment msg {item['id']}: {e}")
                errors.append(str(e))

        # Mark downloaded emails as read so they aren't re-fetched next run
        for item in state.get("classified", []):
            if item["type"] != "vendor_receipt" or not item["has_attachment"]:
                continue
            try:
                service.users().messages().modify(
                    userId="me",
                    id=item["id"],
                    body={"removeLabelIds": ["UNREAD"]},
                ).execute()
                logger.info(f"Marked vendor_receipt {item['id']} as read after download")
            except Exception as e:
                logger.warning(f"Could not mark {item['id']} as read: {e}")

        return {"receipt_paths": receipt_paths, "errors": errors}

    return download_attachment


def _make_generate_node(settings, llm_client):
    """Generate plain-text receipts for bank transactions."""
    receipts_dir = Path(settings.receipts_dir)

    def generate_receipt_node(state: GmailState) -> Dict:
        logger.info("gmail_subgraph › generate_receipt")
        generated = list(state.get("generated_receipts", []))
        receipt_paths = list(state.get("receipt_paths", []))
        errors = list(state.get("errors", []))

        for item in state.get("classified", []):
            if item["type"] != "bank_transaction":
                continue
            try:
                meta = generate_receipt(
                    vendor    = item["vendor"],
                    amount    = item["amount"],
                    date      = item["date"],
                    card_last4= item["card_last4"],
                    out_dir   = receipts_dir,
                    llm_client= llm_client,
                    raw_email = _headers_text(item["msg"]),
                )
                generated.append(meta)
                receipt_paths.append(meta["path"])
                logger.info(f"Generated receipt {meta['receipt_number']} for {item['vendor']}")
            except Exception as e:
                logger.error(f"generate_receipt for msg {item['id']}: {e}")
                errors.append(str(e))

        return {
            "generated_receipts": generated,
            "receipt_paths":      receipt_paths,
            "errors":             errors,
        }

    return generate_receipt_node


def _make_dedup_node(expenses_agent):
    def deduplicate_node(state: GmailState) -> Dict:
        logger.info("gmail_subgraph › deduplicate")
        pairs  = []
        errors = list(state.get("errors", []))

        try:
            pairs = deduplicate_receipts(
                generated_receipts = state.get("generated_receipts", []),
                expenses_agent     = expenses_agent,
            )
        except Exception as e:
            logger.error(f"deduplicate error: {e}")
            errors.append(str(e))

        return {"duplicate_pairs": pairs, "errors": errors}

    return deduplicate_node


def _make_process_receipts_node(expenses_agent):
    """Call expenses_agent.process_receipts() on any newly downloaded attachments."""
    def process_receipts_node(state: GmailState) -> Dict:
        new_paths = state.get("receipt_paths", [])
        if not new_paths:
            logger.info("gmail_subgraph › process_receipts (skipped — no new attachments)")
            return {"expenses_result": {"status": "no_receipts", "successful": 0}}

        logger.info(f"gmail_subgraph › process_receipts ({len(new_paths)} file(s))")
        if not expenses_agent:
            logger.warning("process_receipts: expenses_agent not available")
            return {"expenses_result": {"status": "error", "message": "no expenses_agent"}}

        try:
            result = expenses_agent.process_receipts()
            logger.info(
                f"Expenses processed: {result.get('successful', 0)} OK, "
                f"{result.get('failed', 0)} failed, "
                f"total ${result.get('total_amount', 0):.2f}"
            )
            return {"expenses_result": result}
        except Exception as e:
            logger.error(f"process_receipts node error: {e}")
            return {"expenses_result": {"status": "error", "message": str(e)}}

    return process_receipts_node


def _make_mark_node(gmail_agent):
    def mark_importance(state: GmailState) -> Dict:
        logger.info("gmail_subgraph › mark_importance")
        count  = 0
        errors = list(state.get("errors", []))

        for item in state.get("classified", []):
            if item["is_important"]:
                continue
            try:
                gmail_agent.service.users().messages().modify(
                    userId="me",
                    id=item["id"],
                    body={"removeLabelIds": ["UNREAD"]},
                ).execute()
                count += 1
            except Exception as e:
                logger.error(f"mark_importance msg {item['id']}: {e}")
                errors.append(str(e))

        logger.info(f"Marked {count} messages as read")
        return {"marked_read_count": count, "errors": errors}

    return mark_importance


def _collect_results(state: GmailState) -> Dict:
    """Terminal node — assembles a clean summary dict as `result`."""
    classified    = state.get("classified", [])
    vendor_count  = sum(1 for c in classified if c["type"] == "vendor_receipt")
    bank_count    = sum(1 for c in classified if c["type"] == "bank_transaction")
    receipt_paths = state.get("receipt_paths", [])
    marked        = state.get("marked_read_count", 0)
    expenses      = state.get("expenses_result", {})

    return {
        "result": {
            "status":            "success",
            "processed":         len(classified),
            "marked_read":       marked,
            "attachments_saved": len(receipt_paths),
            "vendor_receipts":   vendor_count,
            "bank_transactions": bank_count,
            "generated_receipts":len(state.get("generated_receipts", [])),
            "duplicates_found":  len(state.get("duplicate_pairs", [])),
            "expenses_processed": expenses.get("successful", 0),
            "expenses_failed":    expenses.get("failed", 0),
            "expenses_total":     expenses.get("total_amount", 0.0),
            "errors":            state.get("errors", []),
            "message": (
                f"Emails: {len(classified)} processed, {marked} marked read | "
                f"Receipts: {len(receipt_paths)} downloaded, "
                f"{expenses.get('successful', 0)} expensed"
            ),
        }
    }


# ---------------------------------------------------------------------------
# Conditional routing
# ---------------------------------------------------------------------------

def _route_after_classify(state: GmailState) -> str:
    """
    After classification, always download attachments first, then
    generate bank receipts. The two paths converge at deduplication.
    """
    has_vendor = any(
        c["type"] == "vendor_receipt" and c["has_attachment"]
        for c in state.get("classified", [])
    )
    has_bank   = any(c["type"] == "bank_transaction" for c in state.get("classified", []))

    if has_vendor:
        return "download"
    if has_bank:
        return "generate"
    return "mark"


def _route_after_download(state: GmailState) -> str:
    has_bank = any(c["type"] == "bank_transaction" for c in state.get("classified", []))
    return "generate" if has_bank else "mark"


def _route_after_generate(state: GmailState) -> str:
    has_generated = bool(state.get("generated_receipts"))
    return "dedup" if has_generated else "mark"


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_gmail_subgraph(gmail_agent, expenses_agent, llm_client, settings):
    """
    Build and compile the Gmail processing subgraph.

    Parameters
    ----------
    gmail_agent     : GmailAgent   — provides .service (Google API client)
    expenses_agent  : ExpensesAgent — for dedup callback
    llm_client      : LLMClient    — shared LLM wrapper
    settings        : Settings     — provides receipts_dir etc.

    Returns
    -------
    Compiled LangGraph graph.  Call with:
        subgraph.invoke({"max_results": 50})
    """
    g = StateGraph(GmailState)

    g.add_node("fetch",            _make_fetch_node(gmail_agent))
    g.add_node("classify",         _make_classify_node(llm_client))
    g.add_node("download",         _make_download_node(gmail_agent, settings))
    g.add_node("process_receipts", _make_process_receipts_node(expenses_agent))
    g.add_node("generate",         _make_generate_node(settings, llm_client))
    g.add_node("dedup",            _make_dedup_node(expenses_agent))
    g.add_node("mark",             _make_mark_node(gmail_agent))
    g.add_node("collect",          _collect_results)

    g.set_entry_point("fetch")
    g.add_edge("fetch", "classify")

    g.add_conditional_edges(
        "classify",
        _route_after_classify,
        {"download": "download", "generate": "generate", "mark": "mark"},
    )
    g.add_edge("download", "process_receipts")
    g.add_conditional_edges(
        "process_receipts",
        _route_after_download,
        {"generate": "generate", "mark": "mark"},
    )
    g.add_conditional_edges(
        "generate",
        _route_after_generate,
        {"dedup": "dedup", "mark": "mark"},
    )
    g.add_edge("dedup",   "mark")
    g.add_edge("mark",    "collect")
    g.add_edge("collect", END)

    return g.compile()


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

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


def gmail_agent_get_body(message: dict) -> str:
    """Extract plain-text body from a Gmail message dict."""
    import base64
    body = ""
    try:
        payload = message.get("payload", {})
        if "parts" in payload:
            for part in payload["parts"]:
                if part.get("mimeType") == "text/plain":
                    raw = part.get("body", {}).get("data", "")
                    if raw:
                        body = base64.urlsafe_b64decode(raw).decode("utf-8", errors="ignore")
                        break
        elif "body" in payload and "data" in payload["body"]:
            body = base64.urlsafe_b64decode(
                payload["body"]["data"]
            ).decode("utf-8", errors="ignore")
    except Exception:
        pass
    return body[:1500]


def _headers_text(message: dict) -> str:
    """Return From/Subject/Date headers as a readable string."""
    headers = {}
    for h in message.get("payload", {}).get("headers", []):
        headers[h["name"]] = h["value"]
    return (
        f"From: {headers.get('From', '')}\n"
        f"Subject: {headers.get('Subject', '')}\n"
        f"Date: {headers.get('Date', '')}\n"
    )


def _get_service_from_msg(msg: dict):
    """
    The message dict already came from the API; we need the service object
    to download attachments.  We store it on the module-level gmail_agent
    reference injected via closure in _make_download_node — but attachment
    download needs the service.  This helper is a no-op placeholder; the
    actual service reference is captured in the closure of _make_download_node.
    """
    raise NotImplementedError(
        "_get_service_from_msg should not be called directly; "
        "use the closure-captured service in _make_download_node."
    )


def _download_parts(service, message: dict, dest_dir: Path) -> list:
    """Download all PDF/image attachments from a message."""
    import base64
    paths = []
    msg_id = message["id"]

    def _walk(parts):
        for part in parts:
            sub = part.get("parts")
            if sub:
                _walk(sub)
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
                ext  = mime.split("/")[-1].replace("jpeg", "jpg")
                fname = f"{msg_id}_{att_id[:8]}.{ext}"
                out   = dest_dir / fname
                out.write_bytes(data)
                paths.append(str(out))
                logger.info(f"Saved attachment → {out}")
            except Exception as e:
                logger.error(f"Attachment download failed: {e}")

    _walk(message.get("payload", {}).get("parts", []))
    return paths


__all__ = ["build_gmail_subgraph", "GmailState"]
