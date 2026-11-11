from __future__ import annotations
# ai_agent/learning/user_rule_store.py
"""
User-assisted self-learning: explicit rules taught by the user (Telegram /review
corrections or the Learning UI), as opposed to patterns/senders auto-learned from
LLM output (cache_pattern.py / cache_sender.py).

Stored in:  ~/.gmail_agent/cache/user_rules.json

How a rule matches (sender + subject + body keywords)
-----------------------------------------------------
A rule remembers WHO sent the email, the stable WORDS of its subject (numbers,
dates and months are dropped) and a handful of distinctive BODY keywords.

  * Sender must match (exact address / display-name alias, or - for a different
    address on the same non-generic domain - with stricter evidence).
  * Evidence must match too:   subject words found  >= 60%   OR
                               body keywords found  >= 60%   OR
                               0.6*subject + 0.4*body >= 0.45
  * A sender with no evidence on its rule (explicit bare rule, or one
    auto-promoted after 3 consistent corrections) matches on sender alone.

Most specific / highest-scoring rule wins; on a tie the MOST RECENT correction wins.

Robustness: rules are reloaded automatically when the file changes (other process /
another Telegram session), writes are atomic and merged, and usage statistics are
flushed lazily instead of rewriting the file on every match.
"""

import atexit
import hashlib
import json
import logging
import os
import re
import threading
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Set

logger = logging.getLogger(__name__)

PROMOTE_AFTER = 3          # consistent distinct corrections before a sender-wide rule is created
_FLUSH_INTERVAL = 30.0     # seconds between lazy usage-stat flushes


def get_cache_dir() -> Path:
    """Same cache dir used by cache_pattern.py / cache_sender.py."""
    cache_dir = Path.home() / ".gmail_agent" / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir


class RuleMatch(NamedTuple):
    rule_id: str
    category: str
    action: str
    confidence: str  # label: "exact_sender_and_subject" | "exact_sender_and_keywords" | ...
    matched_on: str
    score: float = 0.0


# ─── text helpers (shared with rule_builder) ──────────────────────────────

_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_EMAIL_RE = re.compile(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+")
_WORD_RE = re.compile(r"[^\W\d_]{3,}", re.UNICODE)

_STOPWORDS = {
    "the", "and", "for", "you", "your", "yours", "this", "that", "with", "from", "has", "have", "had",
    "was", "were", "are", "will", "just", "about", "into", "not", "but", "all", "any", "can", "our",
    "out", "its", "his", "her", "who", "what", "when", "where", "why", "how", "than", "then", "them",
    "they", "their", "there", "here", "these", "those", "been", "being", "also", "may", "more", "most",
    "new", "now", "get", "got", "see", "per", "off", "one", "two", "via", "too", "very", "would",
    "should", "could", "does", "did", "dear", "hello", "thanks", "thank", "regards", "best", "team",
}
# Email boilerplate that carries no category information
_BOILERPLATE = {
    "unsubscribe", "privacy", "policy", "terms", "conditions", "click", "email", "emails", "mail",
    "please", "view", "browser", "copyright", "rights", "reserved", "mailto", "http", "https", "www",
    "com", "contact", "support", "help", "customer", "service", "message", "receive", "receiving",
    "sent", "reply", "address", "preferences", "manage", "subscription", "follow", "download", "app",
    "website", "site", "link", "button", "online", "login", "sign", "logo", "image", "images",
    "update", "updates", "inc", "ltd", "llc", "corp", "limited", "confidential", "intended",
    "recipient", "delivered", "forward", "forwarded", "advertisement", "offers",
}
# Words that change from email to email and make poor rule keywords
_VOLATILE = {
    "january", "february", "march", "april", "june", "july", "august", "september", "october",
    "november", "december", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
    "sunday", "today", "yesterday", "tomorrow", "week", "month", "year", "daily", "weekly",
}
_SKIP = _STOPWORDS | _BOILERPLATE | _VOLATILE


_GREETING_RE = re.compile(r"(?im)^\s*(?:hello|hi|hey|dear)\s+[^\W\d_]+[ ,!:-]*")


def _strip_noise(text: str) -> str:
    return _EMAIL_RE.sub(" ", _URL_RE.sub(" ", text or ""))


def _strip_greeting(text: str) -> str:
    """Drop 'Hello Alex,' style openers - the recipient's name is in every email, so it is noise."""
    return _GREETING_RE.sub(" ", text or "")


def subject_tokens(subject: str, max_tokens: int = 12) -> List[str]:
    """Stable, lower-case words of a subject line (numbers/dates/stopwords dropped)."""
    seen: List[str] = []
    for w in _WORD_RE.findall(_strip_noise(subject).lower()):
        if w in _SKIP or w in seen:
            continue
        seen.append(w)
        if len(seen) >= max_tokens:
            break
    return seen


def body_keywords(body: str, max_keywords: int = 8, exclude: Iterable[str] = ()) -> List[str]:
    """Most frequent distinctive words (>=4 letters) of the body's first ~2000 chars."""
    skip = _SKIP | {e.lower() for e in exclude}
    words = [w for w in _WORD_RE.findall(_strip_greeting(_strip_noise((body or "")[:2000])).lower())
             if len(w) >= 4 and w not in skip]
    counts = Counter(words)
    first_seen: Dict[str, int] = {}
    for i, w in enumerate(words):
        first_seen.setdefault(w, i)
    ranked = sorted(counts, key=lambda w: (-counts[w], first_seen[w]))
    return ranked[:max_keywords]


def _body_token_set(body: str) -> Set[str]:
    return set(_WORD_RE.findall(_strip_noise((body or "")[:4000]).lower()))


# ─── sender helpers ───────────────────────────────────────────────────────

_GENERIC_DOMAINS = {
    "gmail.com", "googlemail.com", "yahoo.com", "ymail.com", "outlook.com", "hotmail.com", "live.com",
    "msn.com", "icloud.com", "me.com", "mac.com", "aol.com", "proton.me", "protonmail.com", "gmx.com",
    "mail.com", "yandex.com", "qq.com", "163.com", "126.com", "shaw.ca", "telus.net", "rogers.com",
    "bell.net", "sympatico.ca", "comcast.net", "att.net", "verizon.net",
}
_TWO_PART_TLDS = {
    "co.uk", "org.uk", "ac.uk", "gov.uk", "com.au", "net.au", "co.nz", "co.jp", "co.in", "co.za",
    "com.br", "com.cn", "com.mx", "com.sg", "com.hk", "com.tr",
}


def _normalise_sender(sender: str) -> str:
    """Lower-case, strip display name, keep only the email address (if there is one)."""
    if not sender:
        return ""
    match = re.search(r"[\w.+'-]+@[\w.-]*\w", sender.lower())
    return match.group() if match else sender.lower().strip()


def _domain_of(email_addr: str) -> str:
    if "@" not in email_addr:
        return ""
    return email_addr.split("@", 1)[1].strip(".")


def _base_domain(domain: str) -> str:
    """alerts.mail.chase.com -> chase.com ; news.bbc.co.uk -> bbc.co.uk"""
    parts = [p for p in (domain or "").lower().split(".") if p]
    if len(parts) <= 2:
        return ".".join(parts)
    if ".".join(parts[-2:]) in _TWO_PART_TLDS:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _sender_forms(*texts: str) -> Set[str]:
    """Every identity this email presents: whole normalised string + each address in it."""
    forms: Set[str] = set()
    for text in texts:
        if not text:
            continue
        low = text.lower().strip()
        forms.add(_normalise_sender(low))
        forms.update(m.group() for m in re.finditer(r"[\w.+'-]+@[\w.-]*\w", low))
    forms.discard("")
    return forms


class _Ctx(NamedTuple):
    forms: Set[str]
    base_domains: Set[str]
    subject: str
    subj_tokens: Set[str]
    body_tokens: Set[str]


# ─── the store ────────────────────────────────────────────────────────────

class UserRuleStore:
    """Stores and matches user-taught rules: "emails like this one are <category>, do <action>"."""

    def __init__(self):
        self._lock = threading.RLock()
        self.cache_file = get_cache_dir() / "user_rules.json"
        self.rules: List[Dict[str, Any]] = []
        self._stats = {"hits": 0, "misses": 0, "rules_created": 0}
        self._deleted_ids: Set[str] = set()
        self._loaded_mtime = 0.0
        self._dirty = False
        self._last_flush = time.time()
        self._load()

    # ------------------------------------------------------------------ persistence

    def _load(self):
        with self._lock:
            if not self.cache_file.exists():
                logger.info("No user rule store found, starting fresh")
                self.rules, self._loaded_mtime = [], 0.0
                return
            try:
                with open(self.cache_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.rules = data.get("rules", [])
                self._stats = data.get("stats", self._stats)
                self._loaded_mtime = self.cache_file.stat().st_mtime
                logger.info(f"📚 Loaded {len(self.rules)} user rule(s) from {self.cache_file}")
            except Exception as e:
                logger.warning(f"Failed to load user rule store: {e}")
                self.rules = []

    def _maybe_reload(self):
        """Pick up rules written by another process / session since we last looked."""
        try:
            mtime = self.cache_file.stat().st_mtime
        except FileNotFoundError:
            return
        if mtime != self._loaded_mtime:
            logger.info("🔄 user_rules.json changed on disk - reloading")
            self._load()

    def _save(self):
        with self._lock:
            try:
                # Merge rules another process may have added since we loaded (never resurrect deletions)
                if self.cache_file.exists():
                    try:
                        with open(self.cache_file, "r", encoding="utf-8") as f:
                            disk_rules = json.load(f).get("rules", [])
                    except Exception:
                        disk_rules = []
                    mem_ids = {r.get("rule_id") for r in self.rules}
                    for r in disk_rules:
                        rid = r.get("rule_id")
                        if rid and rid not in mem_ids and rid not in self._deleted_ids:
                            self.rules.append(r)

                data = {
                    "version": "2.0",
                    "updated": datetime.now().isoformat(),
                    "rules": self.rules,
                    "stats": self._stats,
                }
                tmp = self.cache_file.with_suffix(".json.tmp")
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2, ensure_ascii=False)
                os.replace(tmp, self.cache_file)  # atomic: a crash can't leave a half-written file
                self._loaded_mtime = self.cache_file.stat().st_mtime
                self._dirty = False
            except Exception as e:
                logger.warning(f"Failed to save user rule store: {e}")

    def flush(self):
        """Persist lazily-updated usage stats (no-op if nothing changed or the file changed under us)."""
        with self._lock:
            if not self._dirty:
                return
            try:
                if self.cache_file.stat().st_mtime != self._loaded_mtime:
                    self._dirty = False   # someone else wrote; their rules matter more than our counters
                    return
            except FileNotFoundError:
                pass
            self._save()

    # ------------------------------------------------------------------ writing rules

    @staticmethod
    def _jaccard(a: Iterable[str], b: Iterable[str]) -> float:
        a, b = set(a), set(b)
        return len(a & b) / len(a | b) if (a or b) else 0.0

    @staticmethod
    def _merge_terms(old: List[str], new: List[str], cap: int) -> List[str]:
        """Terms present in BOTH emails are the stable ones - keep only those once we have >=2;
        otherwise widen with the union so a first confirmation doesn't lose information."""
        both = [t for t in new if t in set(old)]
        if len(both) >= 2:
            return both[:cap]
        return (list(new) + [t for t in old if t not in new])[:cap]

    def add_rule(
        self,
        sender_pattern: str,
        category: str,
        action: str,
        match_scope: str = "exact_sender",
        subject_pattern: Optional[str] = None,
        keywords: Optional[List[str]] = None,
        source_email_hash: Optional[str] = None,
        notes: str = "",
        *,
        sender_alias: Optional[str] = None,
        subject_tokens: Optional[List[str]] = None,
        body_keywords: Optional[List[str]] = None,
    ) -> str:
        """
        Register a rule, or strengthen/replace an equivalent one (same sender + same/similar subject).
        match_scope: "exact_sender" | "sender_domain"
        """
        with self._lock:
            self._maybe_reload()
            sender_pattern = _normalise_sender(sender_pattern)
            alias = _normalise_sender(sender_alias) if sender_alias else None
            if alias == sender_pattern:
                alias = None
            tokens = [t.lower() for t in (subject_tokens or [])]
            bkw = [t.lower() for t in (body_keywords or [])]
            now = datetime.now().isoformat()

            existing = self._find_existing(sender_pattern, match_scope, subject_pattern, tokens)
            if existing is not None:
                rule = existing
                rule["category"], rule["action"] = category, action
                rule["subject_tokens"] = self._merge_terms(
                    rule.get("subject_tokens") or rule.get("keywords", []), tokens, 12) if tokens else rule.get("subject_tokens", [])
                rule["body_keywords"] = self._merge_terms(rule.get("body_keywords", []), bkw, 8) if bkw else rule.get("body_keywords", [])
                rule["keywords"] = rule["subject_tokens"][:6] or (keywords or rule.get("keywords", []))
                rule["subject_pattern"] = rule.get("subject_pattern") or subject_pattern
                if alias:
                    rule["sender_alias"] = alias
                rule["confirmations"] = rule.get("confirmations", 0) + 1
                rule["last_updated"] = now
                rule_id = rule["rule_id"]
                logger.info(f"📚 Updated existing user rule: {rule_id}")
            else:
                rule_id = f"rule_{len(self.rules) + 1}_{int(time.time())}"
                while any(r.get("rule_id") == rule_id for r in self.rules):
                    rule_id += "x"
                self.rules.append({
                    "rule_id": rule_id,
                    "sender_pattern": sender_pattern,
                    "sender_alias": alias,
                    "sender_domain": _domain_of(sender_pattern),
                    "match_scope": match_scope,
                    "subject_pattern": subject_pattern,
                    "subject_tokens": tokens,
                    "body_keywords": bkw,
                    "keywords": tokens[:6] or (keywords or []),
                    "category": category,
                    "action": action,
                    "source_email_hash": source_email_hash,
                    "notes": notes,
                    "created": now,
                    "last_updated": now,
                    "confirmations": 1,
                    "uses": 0,
                })
                self._stats["rules_created"] = self._stats.get("rules_created", 0) + 1
                logger.info(f"📚 New user rule learned: {sender_pattern} → {category}/{action} ({rule_id})")

            self._demote_conflicting_promotions(sender_pattern, category)
            self._maybe_promote(sender_pattern)
            self._save()
            return rule_id

    def _find_existing(self, sender: str, scope: str, subject_pattern: Optional[str], tokens: List[str]):
        for r in self.rules:
            if r.get("auto_promoted") or r.get("sender_pattern") != sender or r.get("match_scope") != scope:
                continue
            if r.get("subject_pattern") == subject_pattern:
                return r
            old = r.get("subject_tokens") or r.get("keywords", [])
            if tokens and old and self._jaccard(tokens, old) >= 0.6:
                return r
        return None

    def _maybe_promote(self, sender: str):
        """Suggest a sender-wide rule after consistent corrections; it remains inactive."""
        if _base_domain(_domain_of(sender)) in _GENERIC_DOMAINS or "@" not in sender:
            return
        specific = [r for r in self.rules
                    if r.get("sender_pattern") == sender and r.get("match_scope") == "exact_sender"
                    and not r.get("auto_promoted")]
        if len(specific) < PROMOTE_AFTER:
            return
        outcomes = {(str(r.get("category", "")).upper(), str(r.get("action", "")).upper()) for r in specific}
        if len(outcomes) != 1:
            return
        category, action = specific[-1]["category"], specific[-1]["action"]
        now = datetime.now().isoformat()
        for r in self.rules:
            if r.get("auto_promoted") and r.get("sender_pattern") == sender:
                r["category"], r["action"], r["last_updated"] = category, action, now
                return
        self.rules.append({
            "rule_id": f"rule_{len(self.rules) + 1}_{int(time.time())}p",
            "sender_pattern": sender, "sender_alias": specific[-1].get("sender_alias"),
            "sender_domain": _domain_of(sender), "match_scope": "exact_sender",
            "subject_pattern": None, "subject_tokens": [], "body_keywords": [], "keywords": [],
            "category": category, "action": action, "source_email_hash": None,
            "notes": f"Auto-promoted after {len(specific)} consistent corrections",
            "auto_promoted": True, "created": now, "last_updated": now, "confirmations": len(specific), "uses": 0,
        })
        logger.info(f"⭐ Suggested unconfirmed sender-wide rule for {sender} → {category}/{action}")

    def _demote_conflicting_promotions(self, sender: str, category: str):
        """A correction that disagrees with a sender-wide promoted rule cancels that promotion."""
        keep = []
        for r in self.rules:
            if (r.get("auto_promoted") and r.get("sender_pattern") == sender
                    and str(r.get("category", "")).upper() != str(category).upper()):
                self._deleted_ids.add(r.get("rule_id", ""))
                logger.info(f"↩️ Demoted sender-wide rule {r.get('rule_id')} after a conflicting correction")
            else:
                keep.append(r)
        self.rules = keep

    def delete_rule(self, rule_id: str) -> bool:
        with self._lock:
            self._maybe_reload()
            before = len(self.rules)
            self.rules = [r for r in self.rules if r.get("rule_id") != rule_id]
            changed = len(self.rules) != before
            if changed:
                self._deleted_ids.add(rule_id)
                self._save()
                logger.info(f"🗑️ Deleted user rule: {rule_id}")
            return changed

    # ------------------------------------------------------------------ matching

    def match(self, sender: str, subject: str, body: str, raw_sender: str = "",
              record_usage: bool = True) -> Optional[RuleMatch]:
        """
        Best matching rule for an incoming email, or None.

        sender      - the classifier's sender string (may be a display name)
        raw_sender  - the raw From header, when available (gives the real address/domain)
        record_usage=False - peek without touching hit/miss/usage counters (used by /review)
        """
        with self._lock:
            self._maybe_reload()
            forms = _sender_forms(raw_sender, sender)
            ctx = _Ctx(
                forms=forms,
                base_domains={_base_domain(_domain_of(f)) for f in forms if "@" in f},
                subject=subject or "",
                subj_tokens=set(subject_tokens(subject or "", max_tokens=40)),
                body_tokens=_body_token_set(body),
            )

            best = None
            for rule in self.rules:
                scored = self._score_rule(rule, ctx)
                if scored is None:
                    continue
                score, label = scored
                key = (round(score, 2), rule.get("last_updated") or rule.get("created") or "")
                if best is None or key > best[0]:
                    best = (key, rule, label, score)

            if best is None:
                if record_usage:
                    self._stats["misses"] = self._stats.get("misses", 0) + 1
                return None

            _, rule, label, score = best
            if record_usage:
                rule["uses"] = rule.get("uses", 0) + 1
                rule["last_used"] = datetime.now().isoformat()
                self._stats["hits"] = self._stats.get("hits", 0) + 1
                self._dirty = True
                if time.time() - self._last_flush > _FLUSH_INTERVAL:
                    self._last_flush = time.time()
                    self.flush()
            return RuleMatch(rule["rule_id"], rule["category"], rule["action"], label, label, round(score, 3))

    @staticmethod
    def _subject_similarity(rule: Dict, ctx: _Ctx) -> Optional[float]:
        """Fraction of the rule's subject words found in this subject (1.0 if its regex matches).
        None = the rule carries no subject evidence."""
        pattern = rule.get("subject_pattern")
        if pattern:
            try:
                if re.search(pattern, ctx.subject, re.IGNORECASE):
                    return 1.0
            except re.error:
                logger.warning(f"Invalid subject_pattern in rule {rule.get('rule_id')}: {pattern}")
        tokens = {t.lower() for t in (rule.get("subject_tokens") or rule.get("keywords") or [])}
        if not tokens:
            return 0.0 if pattern else None
        return len(tokens & ctx.subj_tokens) / len(tokens)

    @staticmethod
    def _body_similarity(rule: Dict, ctx: _Ctx) -> Optional[float]:
        """Fraction of the rule's body keywords found in this body. None = no body evidence.
        Legacy rules (no subject_tokens) used `keywords` against subject OR body, so keep that."""
        kws = rule.get("body_keywords") or ([] if rule.get("subject_tokens") else rule.get("keywords", []))
        kws = {k.lower() for k in kws}
        if not kws:
            return None
        return len(kws & (ctx.body_tokens | ctx.subj_tokens)) / len(kws)

    def _score_rule(self, rule: Dict, ctx: _Ctx):
        """Returns (score, label) or None if the rule doesn't apply."""
        if rule.get("auto_promoted"):
            return None
        rule_sender = (rule.get("sender_pattern") or "").lower()
        if not rule_sender:
            return None
        alias = (rule.get("sender_alias") or "").lower()
        scope = rule.get("match_scope", "exact_sender")

        exact = rule_sender in ctx.forms or bool(alias and alias in ctx.forms)
        rule_base = _base_domain(rule.get("sender_domain") or _domain_of(rule_sender))
        domain_ok = bool(rule_base) and rule_base not in _GENERIC_DOMAINS and rule_base in ctx.base_domains
        sender_full = exact or (scope == "sender_domain" and domain_ok)
        domain_only = (not sender_full) and domain_ok
        if not (sender_full or domain_only):
            return None

        subj = self._subject_similarity(rule, ctx)
        body = self._body_similarity(rule, ctx)

        if sender_full:
            if subj is None and body is None:                     # bare sender / domain rule
                return (0.5, "exact_sender") if exact else (0.4, "sender_domain")
            strong = max(subj or 0.0, body or 0.0)
            combined = 0.6 * (subj or 0.0) + 0.4 * (body or 0.0)
            if strong < 0.6 and combined < 0.45:
                return None
            label = "exact_sender_and_subject" if (subj or 0.0) >= 0.6 else "exact_sender_and_keywords"
            sender_score = 1.0 if exact else 0.8
        else:                                                      # same domain, different address
            if subj is None or subj < 0.6:
                return None
            if body is not None and body < 0.4:
                return None
            if body is None and subj < 0.8:
                return None
            label, sender_score = "sender_domain_and_subject", 0.6

        return 0.4 * sender_score + 0.4 * (subj or 0.0) + 0.2 * (body or 0.0), label

    # ------------------------------------------------------------------ introspection

    def list_rules(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self.rules)

    def get_rule(self, rule_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            for r in self.rules:
                if r.get("rule_id") == rule_id:
                    return dict(r)
        return None

    @staticmethod
    def describe_rule(rule: Dict[str, Any]) -> str:
        """One-line human summary, e.g. 'alerts@chase.com · subject ~ [statement, ready] · body ~ [balance, minimum] → FINANCE_STATEMENT (READ)'."""
        parts = [str(rule.get("sender_pattern", "?"))]
        tokens = rule.get("subject_tokens") or rule.get("keywords") or []
        if tokens:
            parts.append("subject ~ [" + ", ".join(tokens[:5]) + "]")
        if rule.get("body_keywords"):
            parts.append("body ~ [" + ", ".join(rule["body_keywords"][:5]) + "]")
        if not tokens and not rule.get("body_keywords"):
            parts.append("any email from this sender")
        prefix = "Unconfirmed suggestion: " if rule.get("auto_promoted") else ""
        return f"{prefix}{' · '.join(parts)} → {rule.get('category')} ({rule.get('action')})"

    def get_stats(self) -> Dict[str, Any]:
        total = self._stats.get("hits", 0) + self._stats.get("misses", 0)
        hit_rate = round(self._stats.get("hits", 0) / (total + 1) * 100, 1)
        return {
            "total_rules": len(self.rules),
            "hits": self._stats.get("hits", 0),
            "misses": self._stats.get("misses", 0),
            "rules_created": self._stats.get("rules_created", 0),
            "hit_rate": hit_rate,
            "cache_file": str(self.cache_file),
        }

    def clear(self):
        """Clear all user rules."""
        with self._lock:
            self._deleted_ids.update(r.get("rule_id", "") for r in self.rules)
            self.rules = []
            self._stats = {"hits": 0, "misses": 0, "rules_created": 0}
            if self.cache_file.exists():
                self.cache_file.unlink()
            logger.info("User rule store cleared")

    def get_default_action_for_category(self, category: str) -> Optional[str]:
        """Most recent user-confirmed action for a category, or None."""
        category_upper = category.strip().upper()
        matching = [r for r in self.rules if not r.get("auto_promoted")
                    and r.get("category", "").strip().upper() == category_upper]
        if not matching:
            return None
        best = max(matching, key=lambda r: r.get("last_updated") or r.get("created") or "")
        return best.get("action") or None


def hash_email_for_audit(sender: str, subject: str, body: str) -> str:
    """One-way audit hash so we can note *which* email a rule came from without keeping its content."""
    blob = f"{sender}|{subject}|{body}".encode("utf-8", errors="replace")
    return hashlib.sha256(blob).hexdigest()[:16]


# ─── Singleton, matching the convention in cache_pattern.py / cache_sender.py ──
_user_rule_store: Optional[UserRuleStore] = None


def get_user_rule_store() -> UserRuleStore:
    global _user_rule_store
    if _user_rule_store is None:
        _user_rule_store = UserRuleStore()
    return _user_rule_store


def invalidate_user_rule_store() -> None:
    """Discard the in-memory singleton so the next get_user_rule_store() reloads from disk.
    (The store also auto-reloads when the file changes, so this is now belt-and-braces.)"""
    global _user_rule_store
    if _user_rule_store is not None:
        try:
            _user_rule_store.flush()
        except Exception:
            pass
    _user_rule_store = None
    logger.debug("🔄 UserRuleStore singleton invalidated - will reload on next access")


def _flush_at_exit():
    if _user_rule_store is not None:
        try:
            _user_rule_store.flush()
        except Exception:
            pass


atexit.register(_flush_at_exit)
