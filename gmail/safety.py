from __future__ import annotations
# gmail/safety.py
"""
Hard safety policy: some mail must NEVER be auto-marked read, no matter what
the LLM, a pattern cache, a sender cache or a user rule decided.

Explicit YAML force_read overrides sender, subject, confidence and older learned
actions. force_keep/never_read overrides actions in the other direction.
Important mail misclassified into a force_read category can therefore be marked read.

Why: auto-marking read is silent and hides the message from the inbox's unread
count. For government / identity / health / tax / legal / security mail the cost
of a wrong guess is a missed deadline, test result or fraud alert. The system is
deliberately biased toward KEEP (unread, for user review): a wrongly kept
newsletter costs one click; a wrongly read health notice can cost much more.

What is protected ("never READ")
--------------------------------
1. Categories  - `overrides.force_keep` / `overrides.never_read` from category config.
2. Government  - .gov / gc.ca / canada.ca / alberta.ca ... domains, and display names
                 such as "Government of Alberta".
3. Health      - health authorities, patient portals (MyChart / AHS Connect Care),
                 labs and similar senders.
4. Identity    - credit bureaus (TransUnion, Equifax, Experian) and ID-verification /
                 identity-monitoring services.
5. Subject     - sensitive wording (test results, appointment, credit report, fraud
                 alert, notice of assessment, ...) from ANY sender.
6. Confidence  - an auto-READ decision with confidence below
                 GMAIL_READ_MIN_CONFIDENCE (default 0.80) becomes KEEP.

Enforced at several layers (defence in depth)
---------------------------------------------
  classify.py       - downgrades action=read -> keep (before the prompt learner sees it)
  unimportant.py    - refuses to mark protected / low-confidence items read
  helpers.mark_email_read - the single choke point; FAILS CLOSED (see below)
  gmail_agent.py / gmail_api.py - the two other code paths that can set \\Seen

Configuration (no code change needed)
-------------------------------------
  GMAIL_AGENT_PROTECTED_DOMAINS   comma-separated extra sender domains (suffix match)
  GMAIL_AGENT_PROTECTED_KEYWORDS  comma-separated extra words matched in subject /
                                  sender display name (case-insensitive substring)
  GMAIL_READ_MIN_CONFIDENCE       0.0-1.0, default 0.80. 0 disables the confidence gate
                                  (the protected rules above still apply).
  GMAIL_AGENT_ALLOW_UNVERIFIED_READ  "true" lets mark_email_read run when the caller
                                  supplied no message context (default: refuse).
"""

import logging
import os
import re
from dataclasses import dataclass
from email.header import decode_header, make_header
from typing import Any, Iterable, Optional, Set, Tuple

logger = logging.getLogger(__name__)

# ─── 1. CATEGORIES ─────────────────────────────────────────────────────────
# Names match config/categories.yaml. Unknown names are harmless.
# ─── 2. GOVERNMENT SENDER DOMAINS (regex on the domain) ────────────────────
_GOV_DOMAIN_PATTERNS = [
    r"(^|\.)gov$",            # irs.gov, idfpr.illinois.gov
    r"(^|\.)gov\.[a-z.]+$",   # gov.uk, gov.au, gov.ab.ca, mail.gov.bc.ca
    r"(^|\.)gc\.ca$",         # cra-arc.gc.ca and other federal Canadian domains
    r"(^|\.)canada\.ca$",
    r"(^|\.)gouv\.[a-z.]+$",  # gouv.qc.ca, gouv.fr
    r"(^|\.)mil$",
    # Provincial / municipal sites that don't contain "gov"
    r"(^|\.)alberta\.ca$",    # health.alberta.ca, myhealth.alberta.ca, ...
    r"(^|\.)ontario\.ca$",
    r"(^|\.)quebec\.ca$",
    r"(^|\.)saskatchewan\.ca$",
    r"(^|\.)manitoba\.ca$",
    r"(^|\.)novascotia\.ca$",
    r"(^|\.)gnb\.ca$",
    r"(^|\.)yukon\.ca$",
    r"(^|\.)calgary\.ca$",
    r"(^|\.)edmonton\.ca$",
    r"(^|\.)toronto\.ca$",
    r"(^|\.)vancouver\.ca$",
    r"(^|\.)ottawa\.ca$",
]
_GOV_RE = [re.compile(p) for p in _GOV_DOMAIN_PATTERNS]

# ─── 3. HEALTH SENDERS ─────────────────────────────────────────────────────
_HEALTH_DOMAIN_RE = [
    re.compile(r"(^|\.)mychart\."),       # mychart.<hospital>.org, mychart.com, mychart.org
    re.compile(r"(^|\.)nhs\.(uk|net)$"),
]
_HEALTH_DOMAINS = (
    "ahs.ca", "albertahealthservices.ca",           # Alberta Health Services (MyChart / Connect Care)
    "phsa.ca", "fraserhealth.ca", "vch.ca", "islandhealth.ca",
    "interiorhealth.ca", "northernhealth.ca", "healthlinkbc.ca",
    "lifelabs.com", "dynacare.ca", "dynalife.ca",   # medical labs
    "telushealth.com", "uhn.ca", "sickkids.ca",
)

# ─── 4. IDENTITY / CREDIT SENDERS ──────────────────────────────────────────
_IDENTITY_DOMAINS = (
    "transunion.com", "transunion.ca",              # incl. em-tuci.transunion.com
    "equifax.com", "equifax.ca",
    "experian.com", "experian.ca",
    "fico.com", "myfico.com", "annualcreditreport.com",
    "creditkarma.com", "borrowell.com",
    "verified.me", "id.me",
    "lifelock.com", "identityiq.com",
)

# Distinctive tokens matched as plain substrings anywhere in the From header
# (they must work inside camel-case local parts such as
# "DoNotReplyConnectCareMyChart@ahs.ca", where \b word boundaries don't exist).
_SENDER_SUBSTRINGS = (
    "mychart", "connectcare", "patientportal", "patient-portal",
    "transunion", "equifax", "experian",
    "albertahealth", "healthlink",
)

# Generic phrases in the display name ("Government of Alberta", "City of Calgary").
_DISPLAY_NAME_PATTERNS = [re.compile(p, re.IGNORECASE) for p in (
    r"\bgovernment\b", r"\bgouvernement\b", r"\bgovernment of\b",
    r"\bprovince of\b", r"\bministry of\b", r"\bservice canada\b",
    r"\bcanada revenue\b", r"\bservice alberta\b", r"\balberta health\b",
    r"\bpublic health\b", r"\bcity of\b", r"\btown of\b",
)]

# ─── 5. SENSITIVE SUBJECTS (any sender) ────────────────────────────────────
# Intentionally broad: the cost of a false positive is one unread email.
_SENSITIVE_SUBJECT_PATTERNS = [re.compile(p, re.IGNORECASE) for p in (
    # health
    r"\b(test|lab|imaging|blood|screening)\s+results?\b",
    r"\bresults?\s+(are\s+)?(ready|available)\b",
    r"\bappointments?\b", r"\bprescriptions?\b", r"\breferrals?\b",
    r"\bvaccin\w*", r"\bimmuni[sz]ation\w*",
    r"\bhealth\s+(record|card|information|services?)\b",
    r"\bmy\s?chart\b", r"\bmedical\b", r"\bdiagnos\w+", r"\bpatient\b",
    # identity / credit / fraud
    r"\bcredit\s+(report|file|monitoring|alert|score)s?\b",
    r"\bfraud\b", r"\bidentity\b", r"\bsuspicious\b",
    r"\bdata\s+breach\b", r"\bsecurity\s+alert\b",
    # government / legal / tax
    r"\bnotice\s+of\b", r"\b(official|legal)\s+notice\b",
    r"\bsummons\b", r"\bsubpoena\b", r"\bcourt\b", r"\bjury\b",
    r"\btax\s+(return|refund|bill|notice|receipt|slip|assessment|statement|account)s?\b",
    r"\bproperty\s+tax\b", r"\b(t1|t3|t4|t5)\b", r"\b(cra|irs)\b",
    r"\bpassport\b", r"\bdriver'?s?\s+licen[cs]e\b", r"\blicen[cs]e\s+renewal\b",
    r"\bvehicle\s+registration\b", r"\bimmigration\b", r"\bcitizenship\b",
    r"\bsocial\s+insurance\b",
)]

_ADDR_RE = re.compile(r"([\w.+'-]+)@([\w-]+(?:\.[\w-]+)+)")
_BARE_DOMAIN_RE = re.compile(r"^@?\*?@?([\w-]+(?:\.[\w-]+)+)$")

DEFAULT_MIN_READ_CONFIDENCE = 0.80


# ─── helpers ───────────────────────────────────────────────────────────────

def _decode(value: Any) -> str:
    """Decode a possibly MIME-encoded header value (=?UTF-8?B?...?=) to text."""
    text = str(value or "")
    try:
        return str(make_header(decode_header(text)))
    except Exception:
        return text


def _header(msg: Any, name: str) -> str:
    """Read a header from an email.message.Message, a Gmail-API style dict
    ({'payload': {'headers': [...]}}) or a plain dict. Never raises."""
    if msg is None:
        return ""
    try:
        value = msg.get(name, "")
        if value:
            return _decode(value)
    except Exception:
        pass
    try:
        payload = msg.get("payload", {}) or {}
        for h in payload.get("headers", []) or []:
            if str(h.get("name", "")).lower() == name.lower():
                return _decode(h.get("value", ""))
    except Exception:
        pass
    try:
        lowered = name.lower()
        for key in (lowered, "sender" if lowered == "from" else lowered):
            value = msg.get(key, "")
            if value:
                return _decode(value)
    except Exception:
        pass
    return ""


def _domains_of(sender: str) -> Set[str]:
    """Every domain mentioned in the sender string. Checking *all* addresses
    (not just the angle-bracket one) is deliberately conservative: a display
    name that merely mentions a protected domain is still protected."""
    text = _decode(sender).lower()
    found = {m.group(2).strip(".") for m in _ADDR_RE.finditer(text)}
    if not found:
        bare = _BARE_DOMAIN_RE.match(text.strip())
        if bare:  # e.g. a rule pattern like "transunion.com" or "@transunion.com"
            found.add(bare.group(1).strip("."))
    return found


def _domain_of(sender: str) -> str:
    """Back-compat: first domain in the sender string, or ''."""
    domains = sorted(_domains_of(sender))
    return domains[0] if domains else ""


def _suffix_match(domain: str, bases: Iterable[str]) -> bool:
    return any(domain == b or domain.endswith("." + b) for b in bases)


def _env_list(name: str) -> list:
    return [x.strip().lower() for x in os.getenv(name, "").split(",") if x.strip()]


def _extra_domains():
    return _env_list("GMAIL_AGENT_PROTECTED_DOMAINS")


def _extra_keywords():
    return _env_list("GMAIL_AGENT_PROTECTED_KEYWORDS")


def _never_read_categories() -> Set[str]:
    """Protected categories come exclusively from the compiled YAML policy."""
    from .category_config import get_category_config
    return set(get_category_config().get_never_read_categories())


def coerce_confidence(value: Any) -> Optional[float]:
    """Return a 0-1 float, or None if unusable. Accepts 0.9, '0.9', 90, '90%'.
    Values in (1, 100] are read as percentages."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(str(value).strip().rstrip("%")) if isinstance(value, str) else float(value)
    except (TypeError, ValueError):
        return None
    if num != num:  # NaN
        return None
    if 1.0 < num <= 100.0:
        num /= 100.0
    return num if 0.0 <= num <= 1.0 else None


def min_read_confidence() -> float:
    raw = os.getenv("GMAIL_READ_MIN_CONFIDENCE")
    if raw is None or not raw.strip():
        return DEFAULT_MIN_READ_CONFIDENCE
    value = coerce_confidence(raw)
    if value is None:
        logger.warning(f"Invalid GMAIL_READ_MIN_CONFIDENCE={raw!r}; using {DEFAULT_MIN_READ_CONFIDENCE}")
        return DEFAULT_MIN_READ_CONFIDENCE
    return value


# ─── protection checks ─────────────────────────────────────────────────────

def sender_protection_reason(sender: str) -> Optional[str]:
    """Why this sender is protected (short code), or None."""
    text = _decode(sender)
    if not text.strip():
        return None
    lowered = text.lower()
    domains = _domains_of(text)

    for d in domains:
        if any(rx.search(d) for rx in _GOV_RE):
            return "sender:government-domain"
        if _suffix_match(d, _HEALTH_DOMAINS) or any(rx.search(d) for rx in _HEALTH_DOMAIN_RE):
            return "sender:health-provider"
        if _suffix_match(d, _IDENTITY_DOMAINS):
            return "sender:identity-credit"
        if _suffix_match(d, _extra_domains()):
            return "sender:configured-domain"

    if any(tok in lowered for tok in _SENDER_SUBSTRINGS):
        return "sender:known-health-or-identity-name"
    if any(rx.search(text) for rx in _DISPLAY_NAME_PATTERNS):
        return "sender:government-display-name"
    if any(kw in lowered for kw in _extra_keywords()):
        return "sender:configured-keyword"
    return None


def government_sender_reason(sender: str) -> Optional[str]:
    """Why this sender is a GOVERNMENT sender, judged by DOMAIN only (e.g. health.alberta.ca, gov.ab.ca,
    update.ssa.gov, cra-arc.gc.ca), or None. Deliberately narrower than sender_protection_reason(): no
    display-name guessing, because this decides a category, not just "keep it unread"."""
    text = _decode(sender)
    if not text.strip():
        return None
    for d in sorted(_domains_of(text)):
        if any(rx.search(d) for rx in _GOV_RE):
            return f"government-domain:{d}"
    return None


def subject_protection_reason(subject: str) -> Optional[str]:
    text = _decode(subject)
    if not text.strip():
        return None
    if any(rx.search(text) for rx in _SENSITIVE_SUBJECT_PATTERNS):
        return "subject:sensitive-keyword"
    lowered = text.lower()
    if any(kw in lowered for kw in _extra_keywords()):
        return "subject:configured-keyword"
    return None


def protection_reason(category: Optional[str] = None, sender: str = "", subject: str = "") -> Optional[str]:
    """First reason this mail must never be auto-read, or None."""
    from .category_config import get_category_config
    config = get_category_config()
    forced_action = config.get_forced_action(category or "")
    if forced_action == "READ":
        return None
    if forced_action == "KEEP":
        name = str(category or "").strip().upper()
        name = config.get_legacy_category_mappings().get(
            name, config.get_category_aliases().get(name, name),
        )
        return f"category:{name}"
    if category and str(category).upper() in _never_read_categories():
        return f"category:{str(category).upper()}"
    return sender_protection_reason(sender) or subject_protection_reason(subject)


def is_protected_sender(sender: str) -> bool:
    return sender_protection_reason(sender) is not None


def is_protected(category: Optional[str], sender: str = "", subject: str = "") -> bool:
    """True if mail with this category / sender / subject must never be auto-marked read."""
    return protection_reason(category, sender, subject) is not None


def item_protection_reason(item: dict) -> Optional[str]:
    """Check a classified item against category, EVERY sender representation we
    have (raw From header of the underlying message AND the classifier's possibly
    display-name-only `sender`) and the subject."""
    msg = item.get("msg")
    raw_from = _header(msg, "From")
    raw_subject = _header(msg, "Subject")
    category = item.get("primary_category") or item.get("category")
    return (
        protection_reason(category, raw_from, raw_subject)
        or protection_reason(category, item.get("sender", ""), item.get("subject", ""))
    )


def item_is_protected(item: dict) -> bool:
    return item_protection_reason(item) is not None


def dmarc_failure_reason(msg: Any = None) -> Optional[str]:
    """Return a reason for explicit DMARC fail/reject authentication results."""
    if msg is None:
        return None
    results = _header(msg, "Authentication-Results")
    if not results:
        return None
    lowered = re.sub(r"\([^()]*\)", " ", results).lower()
    for part in lowered.replace("\r", " ").replace("\n", " ").split(";"):
        part = part.strip()
        if re.search(r"(?:^|\s)dmarc\s*=\s*(?:fail|failed|reject|temperror|permerror)", part):
            return "sender:dmarc-failed"
    return None


# ─── decisions ─────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ReadDecision:
    allowed: bool
    code: str      # "ok" | "protected" | "low_confidence"
    detail: str


def evaluate_read(item: dict) -> ReadDecision:
    """May this classified item be auto-marked read? Fails closed."""
    category = item.get("primary_category") or item.get("category")
    try:
        from .category_config import get_category_config
        forced = get_category_config().get_forced_action(category or "")
        if forced == "READ":
            return ReadDecision(True, "ok", "configured force_read")
        if forced == "KEEP":
            return ReadDecision(False, "protected", "configured force_keep/never_read")
        reason = item_protection_reason(item)
        if reason:
            return ReadDecision(False, "protected", reason)

        threshold = min_read_confidence()
        if threshold > 0:
            conf = coerce_confidence(item.get("confidence"))
            if conf is None:
                return ReadDecision(False, "low_confidence", "confidence missing or unreadable")
            if conf < threshold:
                return ReadDecision(False, "low_confidence", f"confidence {conf:.2f} below {threshold:.2f}")
        return ReadDecision(True, "ok", "")
    except Exception as e:  # never let a bug here turn into an auto-read
        logger.error(f"Read-policy check failed, keeping unread: {e}")
        return ReadDecision(False, "protected", f"policy check error: {e}")


def enforce_read_policy(item: dict) -> bool:
    """If `item` is action=read but must not be, flip it to KEEP and flag it for
    user review. Apply configured forced actions first. Returns True only when blocked."""
    category = item.get("primary_category") or item.get("category")
    from .category_config import get_category_config
    forced = get_category_config().get_forced_action(category or "")
    if forced == "READ":
        item["action"] = "read"
        item["requires_action"] = False
        item["importance"] = False
        item["needs_review"] = False
        item["review_reason"] = ""
        return False
    if forced == "KEEP" and str(item.get("action", "")).lower() != "read":
        item["action"] = "keep"
        item["requires_action"] = True
        item["importance"] = "important"
        return False
    if str(item.get("action", "")).lower() != "read":
        return False
    decision = evaluate_read(item)
    if decision.allowed:
        return False
    previous = item.get("reason")
    item["action"] = "keep"
    item["requires_action"] = True
    item["importance"] = "important"
    item["needs_review"] = True
    item["review_reason"] = decision.detail
    item["reason"] = (
        f"safety_override[{decision.code}]: {decision.detail}; kept unread for review (was: {previous})"
    )
    logger.warning(
        f"🛡️ Kept unread for review ({decision.code}: {decision.detail}) "
        f"id={str(item.get('id', ''))[:10]}…"
    )
    return True


def mark_read_block_reason(msg: Any = None, item: Optional[dict] = None) -> Optional[str]:
    """Used by the mark_email_read choke point. Returns a reason string if the
    message must NOT be marked read, else None. FAILS CLOSED: with no message
    context there is nothing to verify, so the call is refused unless
    GMAIL_AGENT_ALLOW_UNVERIFIED_READ=true."""
    try:
        if msg is None and not item:
            if os.getenv("GMAIL_AGENT_ALLOW_UNVERIFIED_READ", "").strip().lower() in ("1", "true", "yes"):
                return None
            return "unverifiable: no message context supplied"
        probe = dict(item) if item else {}
        if msg is not None:
            probe["msg"] = msg
        return item_protection_reason(probe)
    except Exception as e:
        return f"policy check error: {e}"