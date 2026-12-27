"""Evaluate the ML category model using Gmail labels named ``ml/<CATEGORY>``.

Run ``python -m gmail.train_from_gmail`` to train on the oldest 80% of each
label and evaluate on the newest 20%. Mail is fetched with BODY.PEEK and the
mailboxes are selected read-only. Add ``--save`` to store all fetched examples
after evaluation; the default is a dry run. Add ``--overwrite`` with ``--save``
to clear previously stored examples before writing the sanitized set.
Use ``--list`` to display the saved feature records without connecting to Gmail.
"""
from __future__ import annotations

import argparse
import email
import re
import sys
from email import policy
from typing import Dict, Iterable, List, Tuple

from .classify import _normalize_table_body
from .helpers import get_email_body, mask_email
from .ml_classifier import THRESHOLD, CategoryClassifier, features
from .preprocessor import preprocess_email
from utils.runtime_paths import resolve_memory_path

PREFIX = "ml/"
MAX_PER_LABEL = 300
MIN_PER_LABEL = 15

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")


def _sanitize_text(text: str, account_emails: Iterable[str]) -> str:
    """Remove/redact account email addresses and raw email handles from ML fields."""
    if not text:
        return ""
    cleaned = text
    normalized_accounts = {addr.strip().lower() for addr in account_emails if addr and "@" in addr}

    for addr in normalized_accounts:
        cleaned = re.sub(re.escape(addr), "<ACCOUNT_EMAIL>", cleaned, flags=re.IGNORECASE)

    def _replace_email(match: re.Match[str]) -> str:
        full = match.group(0).lower()
        domain = match.group(1).lower()
        if full in normalized_accounts:
            return "<ACCOUNT_EMAIL>"
        return f"<EMAIL@{domain}>"

    return _EMAIL_RE.sub(_replace_email, cleaned)


def _sanitize_sender(raw_sender: str, account_emails: Iterable[str]) -> str:
    """Keep sender domain/display context without storing personal Gmail addresses."""
    sanitized = _sanitize_text(raw_sender, account_emails)
    # Collapse angle-bracketed addresses like "Billing <billing@stripe.com>" -> "Billing <EMAIL@stripe.com>"
    return re.sub(r"<\s*<EMAIL@([^>]+)>\s*>", r"<\1>", sanitized).strip()


def fetch_labelled() -> Dict[str, List[Tuple[str, str, str]]]:
    """Fetch examples through the same authenticated Gmail clients as main.py."""
    from .client_factory import get_gmail_clients, transport

    if transport() == "mcp":
        raise RuntimeError(
            "Gmail-label training requires the in-process transport; the configured "
            "MCP interface does not expose label browsing. Set GMAIL_AGENT_TRANSPORT=inprocess."
        )
    clients = get_gmail_clients()
    if not clients:
        raise RuntimeError("No Gmail accounts are configured in MailTiday.")

    configured_emails = [
        getattr(acct, "email", "")
        for acct in clients
        if isinstance(getattr(acct, "email", ""), str) and "@" in getattr(acct, "email", "")
    ]

    collected: Dict[str, List[Tuple[str, str, str]]] = {}
    errors = []
    connected_accounts = 0
    for account in clients:
        email_address = getattr(account, "email", "Gmail account")
        account_emails = configured_emails or ([email_address] if "@" in str(email_address) else [])
        try:
            # Main.py's in-process GmailIMAPClient owns the OAuth/app-password
            # authentication and refresh logic. Use its existing connection rather
            # than retrieving secrets or implementing a second login path here.
            if not hasattr(account, "ensure_connected") or not hasattr(account, "client"):
                raise RuntimeError("This Gmail transport does not provide label browsing.")
            if not account.ensure_connected():
                raise RuntimeError(getattr(account, "auth_error", None) or "Gmail connection failed")
            imap = account.client
            if imap is None:
                raise RuntimeError("Gmail client did not establish an IMAP connection")
            connected_accounts += 1
            with account._lock:
                mailboxes = imap.list_folders()
                labels = sorted(
                    folder[-1].decode("utf-8", errors="replace")
                    if isinstance(folder[-1], bytes) else str(folder[-1])
                    for folder in (mailboxes or [])
                    if folder and (
                        (folder[-1].decode("utf-8", errors="replace")
                         if isinstance(folder[-1], bytes) else str(folder[-1])).startswith(PREFIX)
                    )
                )
                if not labels:
                    print(f"{mask_email(email_address)}: no {PREFIX}<CATEGORY> labels found")
                for folder in labels:
                    category = folder[len(PREFIX):].strip().upper()
                    if not category:
                        continue
                    try:
                        imap.select_folder(folder, readonly=True)
                        uids = imap.search(["ALL"])
                        if not uids:
                            rows = []
                        else:
                            selected_uids = sorted(uids)[-MAX_PER_LABEL:]
                            fetched = imap.fetch(selected_uids, ["BODY.PEEK[]"])
                            rows = []
                            for uid in selected_uids:
                                raw_message = fetched.get(uid, {}).get(b"BODY[]")
                                if not raw_message:
                                    continue
                                msg = email.message_from_bytes(raw_message, policy=policy.default)
                                raw_sender = str(msg.get("From", ""))
                                raw_subject = str(msg.get("Subject", ""))
                                sender = _sanitize_sender(raw_sender, account_emails)
                                subject = _sanitize_text(raw_subject, account_emails)
                                body = preprocess_email(
                                    msg=msg,
                                    raw_sender=sender,
                                    raw_subject=subject,
                                    raw_body=_normalize_table_body(get_email_body(msg, 2000)),
                                )["body"]
                                body = _sanitize_text(body, account_emails)
                                rows.append((sender, subject, body))

                        collected.setdefault(category, []).extend(rows)
                        empty_bodies = sum(not bool(body.strip()) for _, _, body in rows)
                        print(
                            f"{category}: {len(rows)} email(s) from {mask_email(email_address)}, "
                            f"{empty_bodies} empty body/bodies"
                        )
                    except Exception as exc:
                        print(
                            f"WARNING: Could not read {folder!r} for "
                            f"{mask_email(email_address)} ({type(exc).__name__})."
                        )
                # Leave a reusable client's selected mailbox in its normal state.
                try:
                    imap.select_folder("INBOX", readonly=True)
                except Exception:
                    pass
        except Exception as exc:
            errors.append(mask_email(email_address))
            print(f"WARNING: Could not read labels for {mask_email(email_address)} ({type(exc).__name__}).")

    if not connected_accounts:
        raise RuntimeError(
            "Could not connect to any configured Gmail accounts: " + ", ".join(errors)
        )
    for category, rows in sorted(collected.items()):
        if len(rows) < MIN_PER_LABEL:
            print(f"WARNING: {category} has {len(rows)} examples; add at least {MIN_PER_LABEL}.")
    return collected


class _Rows:
    """In-memory example store used for evaluation without modifying saved ML data."""

    def __init__(self, rows):
        self.rows = rows

    def read(self, _kind):
        return dict(enumerate(self.rows))


def evaluate(data: Dict[str, List[Tuple[str, str, str]]]) -> bool:
    """Train on each label's oldest 80%, then score its newest 20%."""
    train, test = [], []
    enough_examples = len(data) >= 2
    for category, rows in sorted(data.items()):
        if len(rows) < MIN_PER_LABEL:
            print(f"Cannot evaluate reliably: {category} has {len(rows)} examples; need {MIN_PER_LABEL}.")
            enough_examples = False
        cut = int(len(rows) * 0.8)
        train.extend({"f": features(*row), "y": category} for row in rows[:cut])
        test.extend((row, category) for row in rows[cut:])

    if len(data) < 2:
        print("Cannot evaluate: add examples for at least two ml/<CATEGORY> labels.")
        return False

    model = CategoryClassifier.__new__(CategoryClassifier)
    model._memory, model._model = _Rows(train), None
    results = [(model.predict(*row), truth) for row, truth in test]
    evaluated = [(guess[0], truth) for guess, truth in results if guess]
    correct = sum(predicted == truth for predicted, truth in evaluated)
    tested = len(test)
    coverage = len(evaluated) / tested if tested else 0.0
    accuracy = correct / len(evaluated) if evaluated else 0.0

    print(f"\nTest on {tested} newest emails at threshold {THRESHOLD:.0%}")
    print(f"Overall: accuracy {accuracy:.0%} on {len(evaluated)} predictions; coverage {coverage:.0%}")
    for category in sorted(data):
        said = [truth for predicted, truth in evaluated if predicted == category]
        total = sum(truth == category for _, truth in results)
        right = said.count(category)
        precision = f"{right / len(said):.0%}" if said else "n/a"
        print(f"{category}: precision {precision} ({right}/{len(said)}), found {right}/{total}")
    return enough_examples


def _reset_examples(classifier: CategoryClassifier) -> None:
    """Clear stored examples if supported by CategoryClassifier."""
    for method_name in ("clear_examples", "reset_examples", "clear"):
        fn = getattr(classifier, method_name, None)
        if callable(fn):
            fn()
            return
    memory = getattr(classifier, "_memory", None)
    if memory is not None and hasattr(memory, "delete_all"):
        memory.delete_all()
        return
    raise RuntimeError(
        "--overwrite requested, but CategoryClassifier has no clear/reset method. "
        "Delete or truncate the ML examples table first, then re-run with --save."
    )


def list_saved_data() -> None:
    """Display locally saved ML examples without connecting to Gmail."""
    path = resolve_memory_path()
    if not path.exists():
        print(f"No saved training data. Database path: {path}")
        return

    classifier = CategoryClassifier(account_id="profile")
    examples = classifier._memory.read("examples")
    print(f"Training data: {len(examples)} example(s) in {path}")
    if not examples:
        print("No saved training examples.")
        return

    for index, (key, row) in enumerate(sorted(examples.items()), start=1):
        feature_list = ", ".join(sorted(row.get("f", []))) or "(no features)"
        print(f"{index}. {row.get('y', 'UNKNOWN')} [{key}]: {feature_list}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate, save, or inspect Gmail ML training examples.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--save", action="store_true", help="Save fetched examples to the local ML database.")
    mode.add_argument("--list", action="store_true", help="Display saved examples without connecting to Gmail.")
    parser.add_argument("--overwrite", action="store_true", help="Clear saved examples before saving; requires --save.")
    args = parser.parse_args()
    if args.overwrite and not args.save:
        parser.error("--overwrite requires --save")
    if args.list:
        list_saved_data()
        return

    try:
        data = fetch_labelled()
    except Exception as exc:
        sys.exit(f"Could not read Gmail training labels: {exc}")
    if not data:
        sys.exit(f"No Gmail labels starting with {PREFIX!r} found.")
    if not evaluate(data):
        return

    if args.save:
        classifier = CategoryClassifier(account_id="profile")
        if args.overwrite:
            _reset_examples(classifier)
        saved = 0
        for category, rows in data.items():
            for row in rows:
                classifier.add_example(*row, category)
                saved += 1
        print(
            f"Saved {saved} training examples to {classifier._memory.path}. "
            "Restart the agent to use the updated model."
        )


if __name__ == "__main__":
    main()