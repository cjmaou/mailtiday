# ai_agent/agents/gmail_triage_agent.py
#
# Dedicated inbox triage agent.
# Runs independently of gmail_subgraph (receipt downloading).
# Fetches unread emails, classifies importance in LLM batches,
# and marks non-important ones as read.
#
# Triggered:
#   1. Immediately on startup (background thread)
#   2. Daily at TRIAGE_RUN_TIME (via APScheduler)
#
# Never touches emails that have the IMPORTANT label (configurable via
# TRIAGE_SKIP_LABELS) or sender domains in TRIAGE_IMPORTANT_DOMAINS.

import json
import logging
import re
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional, Set, TypedDict

from langgraph.graph import END, StateGraph

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Subgraph state
# ---------------------------------------------------------------------------

class TriageState(TypedDict):
    max_results:       int
    mark_read:         bool
    skip_labels:       List[str]          # Gmail label IDs to protect
    important_domains: List[str]          # always-important sender domains
    batch_size:        int

    raw_messages:      List[Dict]         # fetch_unread output
    filtered:          List[Dict]         # after filter_skip_labels
    classified:        List[Dict]         # after batch_classify: {id, msg, is_important, reason}
    marked_read_count: int
    errors:            List[str]


# ---------------------------------------------------------------------------
# Node: fetch_unread
# ---------------------------------------------------------------------------

def _make_fetch_node(gmail_agent):
    def fetch_unread(state: TriageState) -> Dict:
        logger.info("gmail_triage › fetch_unread")
        errors   = []
        messages = []
        try:
            if not gmail_agent.service:
                raise RuntimeError("Gmail service not authenticated")
            results = gmail_agent.service.users().messages().list(
                userId="me",
                labelIds=["INBOX"],
                q="is:unread",
                maxResults=state.get("max_results", 100),
            ).execute()
            for ref in results.get("messages", []):
                try:
                    msg = gmail_agent.service.users().messages().get(
                        userId="me", id=ref["id"],
                        format="metadata",
                        metadataHeaders=["From", "Subject", "Date"],
                    ).execute()
                    messages.append(msg)
                except Exception as e:
                    errors.append(str(e))
        except Exception as e:
            logger.error(f"fetch_unread error: {e}")
            errors.append(str(e))

        logger.info(f"Fetched {len(messages)} unread messages")
        return {"raw_messages": messages, "errors": errors}

    return fetch_unread


# ---------------------------------------------------------------------------
# Node: filter_skip_labels
# ---------------------------------------------------------------------------

def _make_filter_node():
    def filter_skip_labels(state: TriageState) -> Dict:
        logger.info("gmail_triage › filter_skip_labels")
        skip    = set(state.get("skip_labels", ["IMPORTANT"]))
        domains = [d.lower().strip() for d in state.get("important_domains", []) if d.strip()]
        kept    = []
        skipped = 0

        for msg in state.get("raw_messages", []):
            label_ids = set(msg.get("labelIds", []))

            # Protected by Gmail label
            if label_ids & skip:
                skipped += 1
                continue

            # Protected by sender domain
            sender = _get_header(msg, "From").lower()
            if domains and any(d in sender for d in domains):
                skipped += 1
                continue

            kept.append(msg)

        logger.info(f"Filter: kept {len(kept)}, skipped {skipped} (protected)")
        return {"filtered": kept}

    return filter_skip_labels


# ---------------------------------------------------------------------------
# Node: batch_classify
# ---------------------------------------------------------------------------

def _make_classify_node(llm_client):
    def batch_classify(state: TriageState) -> Dict:
        logger.info("gmail_triage › batch_classify")
        messages   = state.get("filtered", [])
        batch_size = max(1, state.get("batch_size", 5))
        classified = []
        errors     = list(state.get("errors", []))

        if not messages:
            return {"classified": [], "errors": errors}

        # Process in batches
        for i in range(0, len(messages), batch_size):
            batch = messages[i: i + batch_size]
            try:
                results = _classify_batch(llm_client, batch)
                classified.extend(results)
            except Exception as e:
                logger.error(f"Batch classify error (batch {i//batch_size}): {e}")
                errors.append(str(e))
                # Safe fallback — mark all in failed batch as important
                for msg in batch:
                    classified.append({
                        "id":           msg["id"],
                        "msg":          msg,
                        "is_important": True,
                        "reason":       f"classification error: {e}",
                    })

        important = sum(1 for c in classified if c["is_important"])
        logger.info(
            f"Classified {len(classified)} emails: "
            f"{important} important, {len(classified) - important} not important"
        )
        return {"classified": classified, "errors": errors}

    return batch_classify


def _classify_batch(llm_client, batch: List[Dict]) -> List[Dict]:
    """Send one LLM call for up to batch_size emails, return classified list."""
    email_blocks = []
    for idx, msg in enumerate(batch, 1):
        sender  = _get_header(msg, "From")
        subject = _get_header(msg, "Subject")
        email_blocks.append(
            f"Email {idx} (id={msg['id']}):\n"
            f"  From: {sender}\n"
            f"  Subject: {subject}"
        )

    prompt = (
        "Classify each email as important or not important.\n\n"
        "Important: real person emailing you directly, work-related, "
        "urgent matter, personal communication, financial alert or action required, "
        "account security.\n\n"
        "Not important: newsletter, promotion, marketing, automated notification, "
        "social media update, shipping update, survey, digest, no-reply sender.\n\n"
        + "\n\n".join(email_blocks)
        + "\n\nReturn ONLY a JSON array, one object per email, in the same order:\n"
        '[{"id":"<id>","is_important":true,"reason":"<brief reason>"},...]\n'
        "No markdown, no explanation."
    )

    response = llm_client.generate(prompt)
    data     = _parse_json_array(response)

    # Build id→result map for safe lookup
    result_map: Dict[str, Dict] = {}
    for item in data:
        mid = str(item.get("id", ""))
        if mid:
            result_map[mid] = item

    classified = []
    for msg in batch:
        mid    = msg["id"]
        result = result_map.get(mid, {})
        classified.append({
            "id":           mid,
            "msg":          msg,
            "is_important": bool(result.get("is_important", True)),
            "reason":       result.get("reason", "unknown"),
        })
    return classified


def _parse_json_array(text: str) -> List[Dict]:
    clean = re.sub(r"```(?:json)?|```", "", text).strip()
    # Try direct parse
    try:
        result = json.loads(clean)
        if isinstance(result, list):
            return result
    except json.JSONDecodeError:
        pass
    # Find [...] block
    m = re.search(r"\[.*\]", clean, re.DOTALL)
    if m:
        try:
            result = json.loads(m.group())
            if isinstance(result, list):
                return result
        except json.JSONDecodeError:
            pass
    logger.warning("Could not parse LLM JSON array response")
    return []


# ---------------------------------------------------------------------------
# Node: mark_read
# ---------------------------------------------------------------------------

def _make_mark_node(gmail_agent):
    def mark_read(state: TriageState) -> Dict:
        logger.info("gmail_triage › mark_read")
        do_mark = state.get("mark_read", True)
        count   = 0
        errors  = list(state.get("errors", []))

        for item in state.get("classified", []):
            if item["is_important"]:
                continue
            if do_mark:
                try:
                    gmail_agent.service.users().messages().modify(
                        userId="me",
                        id=item["id"],
                        body={"removeLabelIds": ["UNREAD"]},
                    ).execute()
                    count += 1
                    logger.debug(
                        f"Marked read: {item['id']} — {item['reason']}"
                    )
                except Exception as e:
                    logger.error(f"mark_read {item['id']}: {e}")
                    errors.append(str(e))
            else:
                # Dry-run — log only
                logger.info(
                    f"[DRY RUN] Would mark read: {item['id']} — {item['reason']}"
                )
                count += 1

        logger.info(
            f"Marked {count} emails as read "
            f"({'dry-run' if not do_mark else 'live'})"
        )
        return {"marked_read_count": count, "errors": errors}

    return mark_read


# ---------------------------------------------------------------------------
# Node: collect
# ---------------------------------------------------------------------------

def _collect_results(state: TriageState) -> Dict:
    classified = state.get("classified", [])
    important  = [c for c in classified if c["is_important"]]
    not_imp    = [c for c in classified if not c["is_important"]]

    return {
        "triage_result": {
            "status":          "success",
            "scanned":         len(state.get("raw_messages", [])),
            "filtered_out":    len(state.get("raw_messages", [])) - len(state.get("filtered", [])),
            "classified":      len(classified),
            "important":       len(important),
            "not_important":   len(not_imp),
            "marked_read":     state.get("marked_read_count", 0),
            "dry_run":         not state.get("mark_read", True),
            "errors":          state.get("errors", []),
            "ran_at":          datetime.now().isoformat(),
            "message": (
                f"Scanned {len(classified)} emails, "
                f"marked {state.get('marked_read_count', 0)} as read"
            ),
        }
    }


# ---------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------

def build_gmail_triage_subgraph(gmail_agent, llm_client):
    """
    Build and compile the Gmail triage subgraph.

    Parameters
    ----------
    gmail_agent  : GmailAgent  — provides authenticated .service
    llm_client   : LLMClient   — shared LLM wrapper

    Returns
    -------
    Compiled LangGraph graph.  Invoke with a TriageConfig dict.
    """
    g = StateGraph(TriageState)

    g.add_node("fetch",    _make_fetch_node(gmail_agent))
    g.add_node("filter",   _make_filter_node())
    g.add_node("classify", _make_classify_node(llm_client))
    g.add_node("mark",     _make_mark_node(gmail_agent))
    g.add_node("collect",  _collect_results)

    g.set_entry_point("fetch")
    g.add_edge("fetch",    "filter")
    g.add_edge("filter",   "classify")
    g.add_edge("classify", "mark")
    g.add_edge("mark",     "collect")
    g.add_edge("collect",  END)

    return g.compile()


# ---------------------------------------------------------------------------
# Triage runner — wraps the subgraph with config loading
# ---------------------------------------------------------------------------

class GmailTriageAgent:
    """
    Thin wrapper around the compiled triage subgraph.
    Loads config from settings, exposes run() for scheduler and startup.
    """

    def __init__(self, settings, gmail_agent, llm_client):
        self.settings    = settings
        self.gmail_agent = gmail_agent
        self.llm_client  = llm_client
        self._subgraph   = build_gmail_triage_subgraph(gmail_agent, llm_client)
        self._lock       = threading.Lock()   # prevent overlapping runs
        logger.info("GmailTriageAgent ready")

    def _build_initial_state(self) -> TriageState:
        s = self.settings
        skip_raw    = getattr(s, "triage_skip_labels",    "IMPORTANT")
        domains_raw = getattr(s, "triage_important_domains", "")

        skip_labels = [
            lbl.strip().upper()
            for lbl in skip_raw.split(",")
            if lbl.strip()
        ]
        domains = [
            d.strip().lower()
            for d in domains_raw.split(",")
            if d.strip()
        ]

        return TriageState(
            max_results       = getattr(s, "triage_max_results",    100),
            mark_read         = getattr(s, "triage_mark_read",      True),
            skip_labels       = skip_labels,
            important_domains = domains,
            batch_size        = getattr(s, "triage_llm_batch_size", 5),
            raw_messages      = [],
            filtered          = [],
            classified        = [],
            marked_read_count = 0,
            errors            = [],
        )

    def run(self) -> Dict[str, Any]:
        """
        Run a triage pass.  Thread-safe — skips if a run is already in progress.
        Returns the triage_result summary dict.
        """
        if not self._lock.acquire(blocking=False):
            logger.info("GmailTriageAgent: run already in progress, skipping")
            return {"status": "skipped", "reason": "already running"}

        try:
            logger.info("=" * 40)
            logger.info("GMAIL TRIAGE STARTED")
            logger.info("=" * 40)
            state  = self._build_initial_state()
            result = self._subgraph.invoke(state)
            summary = result.get("triage_result", {})
            logger.info(f"GMAIL TRIAGE COMPLETE: {summary.get('message', '')}")
            return summary
        except Exception as e:
            logger.error(f"GmailTriageAgent.run() error: {e}", exc_info=True)
            return {"status": "error", "message": str(e)}
        finally:
            self._lock.release()

    def run_in_background(self) -> None:
        """Fire-and-forget: run triage in a daemon thread (startup use)."""
        t = threading.Thread(target=self.run, daemon=True, name="gmail-triage-startup")
        t.start()
        logger.info("GmailTriageAgent: startup run dispatched to background thread")


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _get_header(msg: Dict, name: str) -> str:
    for h in msg.get("payload", {}).get("headers", []):
        if h.get("name", "").lower() == name.lower():
            return h.get("value", "")
    return ""


__all__ = ["GmailTriageAgent", "build_gmail_triage_subgraph"]
