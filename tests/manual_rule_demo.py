"""
Manual end-to-end demo of rule building + applying with the REAL Telegram flow.

    python3 tests/manual_rule_demo.py seed      # 1. put sample emails in your /review queue
    #   -> in Telegram: /review, and for each card tap  ✏️ Wrong category  then the category listed below
    python3 tests/manual_rule_demo.py check     # 2. run follow-up emails through the learned rules
    python3 tests/manual_rule_demo.py cleanup   # 3. remove every sample item and rule it created

Uses your real ~/.gmail_agent data, but only touches items whose id starts with TEST_ and rules whose
sender ends in ".example" - nothing else. Run inside the project virtualenv, from the project root.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sample_emails import SAMPLES as S, apply_to, enqueue_sample  # noqa: E402

# (sample, category the classifier "wrongly" gave, category YOU should pick in Telegram)
TO_TEACH = [
    ("bank_oct",    "MARKETING", "FINANCE_STATEMENT"),
    ("shop_ship_1", "MARKETING", "SHIPPING_UPDATE"),
    ("friend_lunch", "MARKETING", "OTHER"),
]
# (follow-up sample, what a correctly learned rule should return - None = "no rule, LLM decides")
TO_CHECK = [
    ("bank_nov",                     "FINANCE_STATEMENT"),   # next month's statement
    ("bank_other_address",           "FINANCE_STATEMENT"),   # other address, same domain, same kind of mail
    ("bank_other_address_unrelated", None),                  # same domain, security alert
    ("bank_unrelated_same_sender",   None),                  # same address, privacy notice
    ("otherbank_same_words",         None),                  # different company, same words
    ("shop_ship_2",                  "SHIPPING_UPDATE"),     # next order shipped
    ("shop_promo",                   None),                  # same sender, marketing
    ("friend_lunch_next",            "OTHER"),               # same friend, similar subject
    ("stranger_lunch",               None),                  # other gmail.com user, same words
]


def seed():
    for key, wrong, right in TO_TEACH:
        enqueue_sample(S[key], wrong_category=wrong)
        print(f"queued  {S[key]['subject']!r:55} (flagged as {wrong})  ->  tap '{right}'")
    print("\nNow in Telegram:  /review   ->  ✏️ Wrong category  ->  pick the category shown above.")
    print("Each card should close and say '🧠 Rule saved: ...'.  Then run:  manual_rule_demo.py check")


def check():
    bad = 0
    for key, expected in TO_CHECK:
        s, hit = S[key], apply_to(S[key])
        got = hit["category"] if hit else None
        ok = got == expected
        bad += not ok
        how = f"via {hit['confidence']}" if hit else "no rule -> LLM decides"
        print(f"{'✅' if ok else '❌'} {s['subject'][:46]:46} from {s['from'].split('<')[-1].rstrip('>'):34} "
              f"-> {got or '-':18} {how}   (expected {expected or 'no rule'})")
    print("\nAll as expected." if not bad else f"\n{bad} unexpected result(s) - did you tap every card in /review?")


def cleanup():
    from gmail.review_queue import ReviewQueue
    from learning.user_rule_store import get_user_rule_store, invalidate_user_rule_store
    data = ReviewQueue._load()
    gone = [k for k in data["items"] if k.startswith("TEST_")]
    for k in gone:
        del data["items"][k]
    ReviewQueue._save(data)
    store = get_user_rule_store()
    rules = [r["rule_id"] for r in store.list_rules() if str(r.get("sender_pattern", "")).endswith(".example")
             or str(r.get("sender_pattern", "")) == "jane.doe@gmail.com"]
    for rid in rules:
        store.delete_rule(rid)
    invalidate_user_rule_store()
    print(f"removed {len(gone)} queue item(s) and {len(rules)} rule(s)")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    {"seed": seed, "check": check, "cleanup": cleanup}.get(cmd, lambda: print(__doc__))()
