#!/usr/bin/env python3
from __future__ import annotations
"""
scrub_gmail.py
==============

Preprocess exported Gmail messages (individual .eml files, or a Google
Takeout .mbox export) to strip personal / identifying data before the
content is handed off to another pipeline (indexing, ML training,
sharing with a third party, etc).

WHAT IT REDACTS
----------------
- Email addresses          -> consistent tokens, e.g. [EMAIL_9f3a1c2b]
- Phone numbers            -> [PHONE_xxxx]
- SSN-shaped numbers        -> [SSN_xxxx]
- Credit-card-shaped numbers-> [CC_xxxx]
- IP addresses (v4/v6)      -> [IP_xxxx]
- Lines that look like a street address -> [ADDRESS_LINE]
- Noisy / fingerprinting headers (Received, DKIM-Signature, ARC-*,
  Authentication-Results, X-Google-*, X-Gm-Message-State, Return-Path,
  Delivered-To, X-Originating-IP, ...) are dropped entirely
- Attachments: only filename/content-type/size are kept, never the
  bytes. Pass --strip-filenames to also redact the filename.
- (Optional) Person names, if spaCy + an English model are installed;
  otherwise falls back to a light heuristic on greeting/sign-off lines.

Redaction is done with a SALTED HASH, truncated to 8 hex chars, so the
same address/number always maps to the same token *within a single run
using the same salt* (useful for preserving conversation structure)
without you having to store a reversible lookup table. Keep the salt
secret and out of version control if you care about non-reversibility;
by default a random salt is generated per run and printed once (and
optionally saved) so you can reproduce mappings later if you choose to.

USAGE
-----
    # A folder of .eml files -> single JSONL of redacted records
    python3 scrub_gmail.py --input ./eml_exports --output clean.jsonl

    # A Takeout mbox file
    python3 scrub_gmail.py --input "All mail Including Spam and Trash.mbox" --output clean.jsonl

    # Write cleaned .eml files instead of JSONL
    python3 scrub_gmail.py --input ./eml_exports --output ./clean_eml --format eml

    # Also redact attachment filenames, and use a fixed salt for reproducibility
    python3 scrub_gmail.py --input ./eml_exports --output clean.jsonl --strip-filenames --salt mysecretsalt

    # Try name detection too (requires: pip install spacy && python -m spacy download en_core_web_sm)
    python3 scrub_gmail.py --input ./eml_exports --output clean.jsonl --redact-names

No third-party packages are required for the core functionality; only
--redact-names benefits from spaCy if it happens to be installed.
"""

import argparse
import base64
import hashlib
import json
import mailbox
import os
import re
import secrets
import sys
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses
from pathlib import Path

# --------------------------------------------------------------------------
# Header handling
# --------------------------------------------------------------------------

# Headers that primarily leak infrastructure / routing / fingerprinting info
# and rarely matter for downstream content processing. Dropped entirely.
DROP_HEADERS = {
    "received",
    "x-received",
    "arc-seal",
    "arc-message-signature",
    "arc-authentication-results",
    "authentication-results",
    "dkim-signature",
    "domainkey-signature",
    "x-google-smtp-source",
    "x-gm-message-state",
    "x-originating-ip",
    "return-path",
    "delivered-to",
    "x-google-dkim-signature",
    "thread-index",
}

# Headers that contain addresses we want to redact (but keep the header itself)
ADDRESS_HEADERS = {"from", "to", "cc", "bcc", "reply-to", "sender"}

# --------------------------------------------------------------------------
# Regex patterns for body / subject scrubbing
# --------------------------------------------------------------------------

RE_EMAIL = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")

RE_PHONE = re.compile(
    r"(?<!\d)(\+?\d{1,3}[\s.\-]?)?(\(?\d{3}\)?[\s.\-]?)\d{3}[\s.\-]?\d{4}(?!\d)"
)

RE_SSN = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")

RE_CC = re.compile(r"(?<!\d)(?:\d[ \-]?){13,16}(?!\d)")

RE_IPV4 = re.compile(r"(?<!\d)(?:\d{1,3}\.){3}\d{1,3}(?!\d)")

RE_IPV6 = re.compile(r"\b(?:[0-9a-fA-F]{1,4}:){2,7}[0-9a-fA-F]{1,4}\b")

# Heuristic: a line containing a street-address style pattern
RE_ADDRESS_LINE = re.compile(
    r"^\s*\d{1,5}\s+([A-Za-z0-9.'\-]+\s){1,5}"
    r"(Street|St|Avenue|Ave|Boulevard|Blvd|Road|Rd|Lane|Ln|Drive|Dr|Court|Ct|"
    r"Way|Place|Pl|Terrace|Ter|Circle|Cir|Square|Sq|Highway|Hwy)\b.*$",
    re.IGNORECASE | re.MULTILINE,
)

# Heuristic name detection fallback (used only if spaCy isn't available and
# --redact-names is passed): looks at common greeting / sign-off lines.
RE_GREETING = re.compile(
    r"^(Hi|Hello|Hey|Dear)\s+([A-Z][a-zA-Z'\-]+(?:\s[A-Z][a-zA-Z'\-]+)?)\s*[,!]",
    re.MULTILINE,
)
RE_SIGNOFF = re.compile(
    r"^(Best|Regards|Thanks|Cheers|Sincerely|Best regards|Kind regards|Warmly|Talk soon)[, ]*\n+\s*"
    r"([A-Z][a-zA-Z'\-]+(?:\s[A-Z][a-zA-Z'\-]+)?)\s*$",
    re.MULTILINE,
)

try:
    import spacy  # type: ignore

    try:
        _NLP = spacy.load("en_core_web_sm")
    except Exception:
        _NLP = None
except ImportError:
    spacy = None
    _NLP = None


# --------------------------------------------------------------------------
# Core redactor
# --------------------------------------------------------------------------


class Redactor:
    """Applies consistent, salted-hash based redaction across a whole run."""

    def __init__(self, salt: str, redact_names: bool = False):
        self.salt = salt.encode("utf-8")
        self.redact_names = redact_names
        self._cache: dict[str, str] = {}
        self.stats = {
            "emails": 0,
            "phones": 0,
            "ssns": 0,
            "credit_cards": 0,
            "ips": 0,
            "addresses": 0,
            "names": 0,
        }

    def _token(self, value: str, label: str) -> str:
        key = f"{label}:{value.lower().strip()}"
        if key in self._cache:
            return self._cache[key]
        digest = hashlib.sha256(self.salt + key.encode("utf-8")).hexdigest()[:8]
        token = f"[{label}_{digest}]"
        self._cache[key] = token
        return token

    # -- individual field helpers -----------------------------------------

    def redact_email_address(self, addr: str) -> str:
        if not addr:
            return addr
        self.stats["emails"] += 1
        return self._token(addr, "EMAIL")

    # -- bulk text scrubbing ------------------------------------------------

    def _sub_counting(self, pattern: re.Pattern, label: str, text: str) -> str:
        def _repl(m: re.Match) -> str:
            self.stats[label if label in self.stats else label.lower() + "s"] = (
                self.stats.get(label if label in self.stats else label.lower() + "s", 0) + 1
            )
            return self._token(m.group(0), label.upper())

        return pattern.sub(_repl, text)

    def redact_text(self, text: str) -> str:
        if not text:
            return text

        def repl_email(m):
            self.stats["emails"] += 1
            return self._token(m.group(0), "EMAIL")

        def repl_phone(m):
            self.stats["phones"] += 1
            return self._token(m.group(0), "PHONE")

        def repl_ssn(m):
            self.stats["ssns"] += 1
            return self._token(m.group(0), "SSN")

        def repl_cc(m):
            digits = re.sub(r"[ \-]", "", m.group(0))
            if not (13 <= len(digits) <= 16):
                return m.group(0)
            self.stats["credit_cards"] += 1
            return self._token(m.group(0), "CC")

        def repl_ip(m):
            self.stats["ips"] += 1
            return self._token(m.group(0), "IP")

        def repl_addr(m):
            self.stats["addresses"] += 1
            return "[ADDRESS_LINE]"

        text = RE_EMAIL.sub(repl_email, text)
        text = RE_SSN.sub(repl_ssn, text)
        text = RE_CC.sub(repl_cc, text)
        text = RE_PHONE.sub(repl_phone, text)
        text = RE_IPV4.sub(repl_ip, text)
        text = RE_IPV6.sub(repl_ip, text)
        text = RE_ADDRESS_LINE.sub(repl_addr, text)

        if self.redact_names:
            text = self._redact_names(text)

        return text

    def _redact_names(self, text: str) -> str:
        if _NLP is not None:
            doc = _NLP(text)
            # Replace longest spans first to avoid offset issues
            ents = sorted(
                (e for e in doc.ents if e.label_ == "PERSON"),
                key=lambda e: -len(e.text),
            )
            for ent in ents:
                self.stats["names"] += 1
                token = self._token(ent.text, "NAME")
                text = text.replace(ent.text, token)
            return text

        # Fallback heuristic: greetings and sign-offs only
        def repl_greet(m):
            self.stats["names"] += 1
            token = self._token(m.group(2), "NAME")
            return f"{m.group(1)} {token},"

        def repl_sign(m):
            self.stats["names"] += 1
            token = self._token(m.group(2), "NAME")
            return f"{m.group(1)},\n{token}"

        text = RE_GREETING.sub(repl_greet, text)
        text = RE_SIGNOFF.sub(repl_sign, text)
        return text


# --------------------------------------------------------------------------
# Message processing
# --------------------------------------------------------------------------


def redact_headers(msg, redactor: Redactor) -> dict:
    cleaned = {}
    for key in msg.keys():
        lk = key.lower()
        if lk in DROP_HEADERS:
            continue
        if lk in ADDRESS_HEADERS:
            addrs = getaddresses(msg.get_all(key, []))
            redacted_list = []
            for display_name, email_addr in addrs:
                token = redactor.redact_email_address(email_addr) if email_addr else ""
                if display_name:
                    display_name = redactor.redact_text(display_name)
                    redacted_list.append(f"{display_name} <{token}>" if token else display_name)
                else:
                    redacted_list.append(token)
            cleaned[key] = ", ".join(redacted_list)
        elif lk == "subject":
            cleaned[key] = redactor.redact_text(msg.get(key, ""))
        elif lk == "message-id":
            # Hash it too -- can otherwise be used to correlate with the
            # original mailbox / reveal sending MTA info.
            cleaned[key] = redactor._token(msg.get(key, ""), "MSGID")
        elif lk in ("in-reply-to", "references"):
            # Keep threading structure but hash each id consistently.
            raw = msg.get(key, "")
            ids = re.findall(r"<[^>]+>", raw)
            cleaned[key] = " ".join(redactor._token(i, "MSGID") for i in ids) if ids else raw
        else:
            cleaned[key] = msg.get(key, "")
    return cleaned


def extract_body_and_attachments(msg, redactor: Redactor, strip_filenames: bool):
    text_parts = []
    html_parts = []
    attachments = []

    if msg.is_multipart():
        parts = msg.walk()
    else:
        parts = [msg]

    for part in parts:
        if part.is_multipart():
            continue
        content_type = part.get_content_type()
        disposition = part.get_content_disposition()  # 'attachment', 'inline', or None

        if disposition == "attachment" or (
            part.get_filename() and disposition != "inline"
        ):
            filename = part.get_filename() or "unnamed"
            if strip_filenames:
                filename = redactor._token(filename, "FILE")
            try:
                payload = part.get_payload(decode=True) or b""
                size = len(payload)
            except Exception:
                size = None
            attachments.append(
                {
                    "filename": filename,
                    "content_type": content_type,
                    "size_bytes": size,
                }
            )
            continue

        if content_type == "text/plain":
            try:
                text = part.get_content()
            except Exception:
                text = (part.get_payload(decode=True) or b"").decode(
                    "utf-8", errors="replace"
                )
            text_parts.append(redactor.redact_text(text))
        elif content_type == "text/html":
            try:
                html = part.get_content()
            except Exception:
                html = (part.get_payload(decode=True) or b"").decode(
                    "utf-8", errors="replace"
                )
            html_parts.append(redactor.redact_text(html))

    return "\n".join(text_parts), "\n".join(html_parts), attachments


def process_message(raw_bytes: bytes, redactor: Redactor, strip_filenames: bool) -> dict:
    msg = BytesParser(policy=policy.default).parsebytes(raw_bytes)
    headers = redact_headers(msg, redactor)
    body_text, body_html, attachments = extract_body_and_attachments(
        msg, redactor, strip_filenames
    )
    return {
        "headers": headers,
        "body_text": body_text,
        "body_html": body_html,
        "attachments": attachments,
    }


def build_eml_from_record(record: dict) -> bytes:
    """Rebuild a minimal, redacted .eml file from a processed record."""
    from email.message import EmailMessage

    out = EmailMessage()
    for k, v in record["headers"].items():
        try:
            out[k] = v
        except Exception:
            # Some header values may not round-trip cleanly; skip rather than crash.
            continue
    body = record["body_text"] or "(no plain-text body)"
    out.set_content(body)
    if record["body_html"]:
        out.add_alternative(record["body_html"], subtype="html")
    for att in record["attachments"]:
        note = f"[attachment redacted: {att['filename']} ({att['content_type']}, {att['size_bytes']} bytes)]"
        out.get_body(preferencelist=("plain",)).set_content(
            out.get_body(preferencelist=("plain",)).get_content() + "\n" + note
        )
    return bytes(out)


# --------------------------------------------------------------------------
# Input discovery: .eml files or .mbox
# --------------------------------------------------------------------------


def iter_input_messages(input_path: Path):
    """Yields raw message bytes from either a directory of .eml files or an .mbox file."""
    if input_path.is_dir():
        for p in sorted(input_path.rglob("*.eml")):
            yield p.name, p.read_bytes()
    elif input_path.is_file():
        if input_path.suffix.lower() == ".eml":
            yield input_path.name, input_path.read_bytes()
        else:
            # Assume mbox format (Google Takeout export)
            mbox = mailbox.mbox(str(input_path), factory=lambda f: f)
            for i, msg in enumerate(mbox):
                data = msg if isinstance(msg, (bytes, bytearray)) else msg.read()
                yield f"message_{i}.eml", data
    else:
        raise FileNotFoundError(f"Input path not found: {input_path}")


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def main():
    ap = argparse.ArgumentParser(
        description="Strip personal data from exported Gmail messages before further processing."
    )
    ap.add_argument("--input", required=True, help="Folder of .eml files, a single .eml, or a Takeout .mbox file")
    ap.add_argument("--output", required=True, help="Output .jsonl file (format=json) or output folder (format=eml)")
    ap.add_argument("--format", choices=["json", "eml"], default="json", help="Output format (default: json)")
    ap.add_argument("--salt", default=None, help="Salt for consistent pseudonymization. Random if not given (printed once).")
    ap.add_argument("--strip-filenames", action="store_true", help="Also redact attachment filenames")
    ap.add_argument("--redact-names", action="store_true", help="Attempt to redact person names (uses spaCy if installed, else a light heuristic)")
    args = ap.parse_args()

    salt = args.salt or secrets.token_hex(16)
    if not args.salt:
        print(f"[i] No --salt given. Using random salt for this run: {salt}", file=sys.stderr)
        print("    Save it if you need the same pseudonyms across multiple runs.", file=sys.stderr)

    if args.redact_names and _NLP is None:
        print(
            "[i] --redact-names requested but spaCy/en_core_web_sm not available; "
            "falling back to a basic greeting/sign-off heuristic (less thorough).",
            file=sys.stderr,
        )

    redactor = Redactor(salt=salt, redact_names=args.redact_names)
    input_path = Path(args.input)

    count = 0

    if args.format == "json":
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8") as f:
            for name, raw in iter_input_messages(input_path):
                try:
                    record = process_message(raw, redactor, args.strip_filenames)
                except Exception as e:
                    print(f"[!] Failed to process {name}: {e}", file=sys.stderr)
                    continue
                record["_source_filename"] = name
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
                count += 1
    else:
        out_dir = Path(args.output)
        out_dir.mkdir(parents=True, exist_ok=True)
        for name, raw in iter_input_messages(input_path):
            try:
                record = process_message(raw, redactor, args.strip_filenames)
                eml_bytes = build_eml_from_record(record)
            except Exception as e:
                print(f"[!] Failed to process {name}: {e}", file=sys.stderr)
                continue
            out_file = out_dir / f"clean_{Path(name).stem}.eml"
            out_file.write_bytes(eml_bytes)
            count += 1

    print(f"[+] Processed {count} message(s).", file=sys.stderr)
    print("[+] Redaction counts:", redactor.stats, file=sys.stderr)


if __name__ == "__main__":
    main()
