"""Add training rows (from/sender, subject, body, category) to a COPY of the dataset.

  python3 -m gmail.add_training_data --import gmail/my_emails.csv
  python3 -m gmail.add_training_data --generate 60
The original CSV is never modified.
"""
import argparse, csv, itertools, random, re
from collections import Counter

FIELDS = ["sender", "subject", "body", "category"]

# category: (subjects, main sentences, closing sentences)
T = {
 "URGENT_ACTION_REQUIRED": (
  ["Action needed today", "Final warning before suspension", "Your service ends tomorrow", "Deadline tonight"],
  ["Your {thing} will be cancelled {when} unless you respond.", "The payment for your {thing} failed and access stops {when}.", "Your {thing} expires {when} and will not renew automatically."],
  ["Act now to avoid losing coverage.", "Update your details immediately.", "Late requests cannot be accepted."]),
 "NEEDS_REVIEW": (
  ["Quick one", "Re: that", "(no subject)", "Following up"],
  ["Can you handle the {vague} from before?", "I changed the {vague}, check the other one.", "Not sure the {vague} is right."],
  ["Let me know.", "Sent from my phone.", "Will explain later."]),
 "FINANCE_EXPENSE": (
  ["Receipt for your {buy}", "You paid for {buy}", "Order paid: {buy}", "Invoice settled"],
  ["We charged {amt} to your card for the {buy}.", "Your purchase of the {buy} totalled {amt}.", "Payment of {amt} for the {buy} was successful."],
  ["Keep this for your expense claim.", "Nothing more is due.", "Tax is included in the total."]),
 "CAREER": (
  ["Offer of employment: {role}", "Welcome aboard, {role}", "Your offer letter", "We would like to hire you"],
  ["We are pleased to offer you the {role} position.", "You have been selected for the {role} role.", "Attached is your contract for the {role} job."],
  ["Please sign and return it {when}.", "Your salary and start date are enclosed.", "Reply to accept the offer."]),
 "JOB_SEARCH": (
  ["New {role} openings", "Jobs matching your profile", "Application received: {role}", "Your weekly job alert"],
  ["Several employers are hiring for {role} positions near you.", "We received your application for the {role} vacancy.", "A recruiter viewed your resume for a {role} opening."],
  ["Apply before the listing closes.", "We will contact shortlisted candidates.", "Update your profile to see more matches."]),
 "PERSONAL": (
  ["You are invited: {event}", "Join us for the {event}", "{event} this weekend", "RSVP for the {event}"],
  ["Everyone is getting together for a {event} {when}.", "Our club is hosting a {event} {when}.", "Come along to the neighbourhood {event} {when}."],
  ["Bring a friend.", "Tell us if you can make it.", "Food and music provided."]),
 "GOVERNMENT": (
  ["Official notice: {gov}", "Your {gov} status", "{gov} reminder", "Municipal update on your {gov}"],
  ["The agency has reviewed your {gov}.", "Your {gov} has been processed by the ministry.", "Residents must confirm their {gov} with the city office."],
  ["Sign in to the government portal for details.", "Quote your reference number.", "This notice is for your records."]),
}
SLOTS = {
 "thing": ["insurance policy", "phone plan", "domain name", "account", "membership"],
 "when": ["today", "tonight", "on Friday", "within 24 hours", "next week"],
 "vague": ["file", "item", "change", "thing", "list"],
 "buy": ["laptop stand", "hotel parking", "team lunch", "printer ink", "software licence"],
 "amt": ["$18.40", "$62.00", "$129.99", "$7.25", "$310.50"],
 "role": ["data analyst", "nurse", "electrician", "designer", "accountant"],
 "event": ["barbecue", "book club", "trivia night", "charity run", "potluck"],
 "gov": ["tax return", "permit application", "vehicle registration", "benefit claim", "voter record"],
 "issue": ["login problem", "missing parcel", "billing error", "app crash", "refund"],
}
OPENERS = ["", "Hello, ", "Hi there, ", "Good morning. ", "Dear customer, "]


class DatasetGuardrails:
    """Modular, toggleable data-quality guardrails for email training CSVs."""

    def __init__(
        self,
        enabled: bool = True,
        min_rows: int = 25,
        min_domains: int = 3,
        max_synthetic_share: float = 0.40,
        synthetic_domains: tuple[str, ...] = ("sample.local",),
        strict: bool = False,
    ):
        self.enabled = enabled
        self.min_rows = min_rows
        self.min_domains = min_domains
        self.max_synthetic_share = max_synthetic_share
        self.synthetic_domains = tuple(d.lower() for d in synthetic_domains)
        self.strict = strict

    @staticmethod
    def _domain(sender: str) -> str:
        s = (sender or "").strip().lower()
        m = re.search(r"@([a-z0-9.-]+\.[a-z]{2,})", s)
        return m.group(1) if m else ""

    def check(self, rows: list[dict], conflicts: list[str] | None = None) -> list[str]:
        if not self.enabled:
            return []

        warnings: list[str] = []
        if conflicts:
            warnings.append(f"label_conflicts={len(conflicts)} (sample: {conflicts[0]})")

        by_cat: dict[str, list[dict]] = {}
        for r in rows:
            by_cat.setdefault(r.get("category", ""), []).append(r)

        for cat, items in sorted(by_cat.items()):
            if cat == "NEEDS_REVIEW":
                continue
            n = len(items)
            domains = {self._domain(r.get("sender", "")) for r in items} - {""}
            synth_n = sum(1 for r in items if self._domain(r.get("sender", "")) in self.synthetic_domains)
            synth_share = synth_n / n if n else 0.0

            if n < self.min_rows:
                warnings.append(f"{cat}: thin class (rows={n} < {self.min_rows})")
            if len(domains) < self.min_domains:
                warnings.append(f"{cat}: low domain diversity (domains={len(domains)} < {self.min_domains})")
            if synth_share > self.max_synthetic_share:
                warnings.append(
                    f"{cat}: high synthetic share ({synth_share:.0%} > {self.max_synthetic_share:.0%})"
                )

        for w in warnings:
            print(f"GUARDRAIL WARNING: {w}")

        if self.strict and warnings:
            raise SystemExit(f"Guardrails failed with {len(warnings)} issue(s) (--strict).")
        return warnings


def key(r):
    return tuple(re.sub(r"\W+", " ", r[f].lower()).strip() for f in ("subject", "body"))

def generate(n, seed=0):
    rng = random.Random(seed)
    for cat, (subjects, mains, closes) in T.items():
        combos = list(itertools.product(subjects, mains, closes))
        for subject, main, close in rng.sample(combos, min(n, len(combos))):
            v = {k: rng.choice(x) for k, x in SLOTS.items()}
            yield {"sender": "synthetic@sample.local", "subject": subject.format(**v),
                   "body": f"{rng.choice(OPENERS)}{main.format(**v)} {close}", "category": cat}

def load(path, known):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for i, raw in enumerate(csv.DictReader(fh), 2):
            r = {k.strip().lower(): (v or "").strip() for k, v in raw.items() if k}
            r["sender"] = r.get("sender") or r.get("from", "")
            if r.get("category") not in known or not (r.get("subject") or r.get("body")):
                print(f"skipped line {i}: category={r.get('category')!r}, columns={list(r)}")
                continue
            yield {f: r.get(f, "") for f in FIELDS}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="gmail/public_emails.csv")
    ap.add_argument("--out", default="gmail/public_emails_augmented.csv")
    ap.add_argument("--import", dest="imp", help="labelled CSV of real mail")
    ap.add_argument("--generate", type=int, default=0, help="synthetic rows per weak category")
    ap.add_argument("--allow", nargs="+", default=[], help="new category names to accept")
    ap.add_argument("--no-guardrails", action="store_true", help="skip DatasetGuardrails checks")
    ap.add_argument("--strict", action="store_true", help="exit non-zero on guardrail warnings")
    a = ap.parse_args()
    with open(a.base, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    seen = {key(r): r["category"] for r in rows}
    new = list(load(a.imp, set(seen.values()) | set(a.allow))) if a.imp else []
    new += list(generate(a.generate))
    added = Counter()
    conflicts = []
    for r in new:
        k = key(r)
        if k in seen:
            if seen[k] != r["category"]:
                msg = f"{r['subject']!r} ({seen[k]} vs {r['category']})"
                print(f"label conflict, skipped: {msg}")
                conflicts.append(msg)
            continue
        seen[k] = r["category"]
        rows.append(r)
        added[r["category"]] += 1

    DatasetGuardrails(
        enabled=not a.no_guardrails,
        strict=a.strict,
    ).check(rows, conflicts=conflicts)

    with open(a.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"added {sum(added.values())} rows -> {a.out} ({len(rows)} total): {dict(added)}")

if __name__ == "__main__":
    main()