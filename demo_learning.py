from __future__ import annotations
"""
Standalone demo of the learning/ package — run directly to see the full
"user uploads a labeled email -> system remembers -> next similar email
is auto-classified" flow, using a temp cache dir so it doesn't touch your
real ~/.gmail_agent/cache/.
"""
import os
import tempfile
from pathlib import Path

# Redirect the cache dir for this demo run only.
tmp_home = tempfile.mkdtemp()
os.environ["HOME"] = tmp_home  # Path.home() honors $HOME on posix

import sys
sys.path.insert(0, str(Path(__file__).parent))

from learning import build_rule_from_record, get_user_rule_store, check_user_rules

# ---------------------------------------------------------------------------
# 1. Simulate a scrubbed email the user uploads (shape matches scrub_gmail.py)
# ---------------------------------------------------------------------------
scrubbed_record = {
    "headers": {
        "From": "[EMAIL_2d09e678] <alerts@chasenotify.example.com>",
        "Subject": "Your order #48213 has shipped",
    },
    "body_text": "Your package is on its way. Track it using the link below.",
}
# NOTE: in real usage the sender should be the actual (scrubbed-safe) address
# used for matching — using the real routable address, not the PII token,
# since the sender address itself is the matching key, not personal data.
real_sender = "alerts@chasenotify.example.com"

print("=== Step 1: user labels this email ===")
rule_id = build_rule_from_record(
    record={
        "headers": {"From": real_sender, "Subject": scrubbed_record["headers"]["Subject"]},
        "body_text": scrubbed_record["body_text"],
    },
    category="SHIPPING_UPDATE",
    action="READ",
    match_scope="sender_and_subject",
    notes="Taught via demo",
)
print(f"Created rule: {rule_id}")

store = get_user_rule_store()
print("\nStored rules:")
for r in store.list_rules():
    print(f"  {r['rule_id']}: sender={r['sender_pattern']} subject_pattern={r['subject_pattern']!r} "
          f"-> {r['category']}/{r['action']}")

# ---------------------------------------------------------------------------
# 2. A new, similar email arrives later (different order number)
# ---------------------------------------------------------------------------
print("\n=== Step 2: a new, similar email arrives ===")
new_sender = "alerts@chasenotify.example.com"
new_subject = "Your order #99871 has shipped"
new_body = "Your package is on its way."

hit = check_user_rules(new_sender, new_subject, new_body)
print(f"Match result: {hit}")
assert hit is not None, "Expected the new email to match the learned rule"
assert hit["category"] == "SHIPPING_UPDATE"
assert hit["action"] == "READ"
print("✅ New email auto-classified from the user-taught rule, no LLM call needed.")

# ---------------------------------------------------------------------------
# 3. A different, unrelated email should NOT match
# ---------------------------------------------------------------------------
print("\n=== Step 3: unrelated email should not match ===")
no_hit = check_user_rules("someone@random.example.com", "Let's grab lunch", "Hey, free Tuesday?")
print(f"Match result: {no_hit}")
assert no_hit is None
print("✅ Correctly did not match.")

# ---------------------------------------------------------------------------
# 4. Stats + clear
# ---------------------------------------------------------------------------
print("\n=== Step 4: stats & clearing ===")
print(store.get_stats())
store.clear()
print("Cleared. Rules remaining:", len(store.list_rules()))

print("\nAll checks passed.")
