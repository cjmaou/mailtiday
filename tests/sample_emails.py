"""
Sample emails shared by test_user_rules.py and manual_rule_demo.py.

All senders use the reserved ".example" TLD (plus gmail.com / lifelabs.com for the
special cases), so nothing here can collide with a real vendor.

Each sample:  id, from (raw From header), display (what classify.py calls `sender`),
              subject, body
"""
import sys
from email.message import EmailMessage
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

SAMPLES = {
    # ── NorthBank: monthly statements ─────────────────────────────────────────────
    "bank_oct": {
        "id": "TEST_bank_oct",
        "from": "NorthBank <statements@northbank.example>", "display": "NorthBank",
        "subject": "Your October 2026 statement is ready",
        "body": ("Hello Alex,\n\nYour NorthBank credit card statement for October is now available.\n\n"
                 "Statement balance: $1,204.55\nMinimum payment due: $35.00\n"
                 "Payment due date: November 14, 2026\nAccount ending in 4821\n\n"
                 "View your statement securely at https://online.northbank.example/statements\n\n"
                 "To manage preferences visit https://northbank.example/preferences\n"
                 "(c) 2026 NorthBank Inc. All rights reserved."),
    },
    "bank_nov": {   # same sender, next month: new numbers, new month, same wording
        "id": "TEST_bank_nov",
        "from": "NorthBank <statements@northbank.example>", "display": "NorthBank",
        "subject": "Your November 2026 statement is ready",
        "body": ("Hello Alex,\n\nYour NorthBank credit card statement for November is now available.\n\n"
                 "Statement balance: $98.10\nMinimum payment due: $10.00\n"
                 "Payment due date: December 14, 2026\nAccount ending in 4821\n\n"
                 "View your statement securely at https://online.northbank.example/statements"),
    },
    "bank_other_address": {   # different address, same company/domain, same kind of mail
        "id": "TEST_bank_other_addr",
        "from": "NorthBank Alerts <alerts@mail.northbank.example>", "display": "NorthBank Alerts",
        "subject": "Your December 2026 statement is ready",
        "body": ("Your credit card statement for December is now available.\n"
                 "Statement balance: $310.00\nMinimum payment due: $15.00\nAccount ending in 4821"),
    },
    "bank_other_address_unrelated": {   # same domain, different kind of mail
        "id": "TEST_bank_other_addr_x",
        "from": "NorthBank Alerts <alerts@mail.northbank.example>", "display": "NorthBank Alerts",
        "subject": "Security alert: new device signed in",
        "body": "We noticed a sign in from a new device. If this was not you, reset your password immediately.",
    },
    "bank_unrelated_same_sender": {   # same address, different kind of mail
        "id": "TEST_bank_priv",
        "from": "NorthBank <statements@northbank.example>", "display": "NorthBank",
        "subject": "Important changes to our privacy agreement",
        "body": "We have revised our agreement with customers. Changes take effect next quarter. No action needed.",
    },
    "otherbank_same_words": {   # different company, same words - must NOT match
        "id": "TEST_otherbank",
        "from": "SouthTrust <billing@southtrust.example>", "display": "SouthTrust",
        "subject": "Your November 2026 statement is ready",
        "body": ("Your statement is now available. Statement balance: $50.00. "
                 "Minimum payment due: $5.00. Account ending in 9911."),
    },

    # ── ShopSphere: ONE sender, two kinds of mail ─────────────────────────────────
    "shop_ship_1": {
        "id": "TEST_shop_ship_1",
        "from": "ShopSphere <no-reply@shopsphere.example>", "display": "ShopSphere",
        "subject": "Your order #48213 has shipped",
        "body": ("Good news! Your order #48213 has shipped.\nCarrier: FastParcel\n"
                 "Tracking number: FP123456789\nEstimated delivery: Thursday\n"
                 "Items: 1 x USB-C cable\nTrack your package at https://shopsphere.example/track"),
    },
    "shop_ship_2": {
        "id": "TEST_shop_ship_2",
        "from": "ShopSphere <no-reply@shopsphere.example>", "display": "ShopSphere",
        "subject": "Your order #50987 has shipped",
        "body": ("Good news! Your order #50987 has shipped.\nCarrier: SwiftPost\n"
                 "Tracking number: SP998877\nEstimated delivery: Monday\nItems: 2 x phone case"),
    },
    "shop_promo": {
        "id": "TEST_shop_promo",
        "from": "ShopSphere <no-reply@shopsphere.example>", "display": "ShopSphere",
        "subject": "Flash sale: 40% off everything this weekend",
        "body": "Huge savings! Shop the sale now and save big on electronics, home and more. Offer ends Sunday.",
    },

    # ── Personal addresses on a generic domain ───────────────────────────────────
    "friend_lunch": {
        "id": "TEST_friend_lunch",
        "from": "Jane Doe <jane.doe@gmail.com>", "display": "Jane Doe",
        "subject": "Lunch on Friday?",
        "body": "Hey, are you free for lunch on Friday? Thinking noon at the usual place.",
    },
    "friend_lunch_next": {
        "id": "TEST_friend_lunch_next",
        "from": "Jane Doe <jane.doe@gmail.com>", "display": "Jane Doe",
        "subject": "Lunch next week?",
        "body": "Hi again, how about lunch next week? Same place works for me.",
    },
    "stranger_lunch": {   # a different gmail user using the same words - must NOT match
        "id": "TEST_stranger_lunch",
        "from": "Eve Smith <eve.smith@gmail.com>", "display": "Eve Smith",
        "subject": "Lunch on Friday?",
        "body": "Hey, are you free for lunch on Friday? Thinking noon at the usual place.",
    },

    # ── Protected sender (health) ────────────────────────────────────────────────
    "lab_results": {
        "id": "TEST_lab",
        "from": "LifeLabs <results@lifelabs.com>", "display": "LifeLabs",
        "subject": "Your lab results are available",
        "body": "Your results are ready. Sign in to the patient portal to view them.",
    },

    # ── Streamly: three DIFFERENT subjects, same sender (promotion test) ─────────
    "stream_1": {
        "id": "TEST_stream_1",
        "from": "Streamly <info@streamly.example>", "display": "Streamly",
        "subject": "Your weekly picks are here",
        "body": "Top picks for you this week: new comedies, thrillers and documentaries.",
    },
    "stream_2": {
        "id": "TEST_stream_2",
        "from": "Streamly <info@streamly.example>", "display": "Streamly",
        "subject": "New releases landing soon",
        "body": "Coming soon: three original series and a blockbuster movie premiere.",
    },
    "stream_3": {
        "id": "TEST_stream_3",
        "from": "Streamly <info@streamly.example>", "display": "Streamly",
        "subject": "Don't miss the season finale",
        "body": "The season finale airs tonight. Catch up before it starts.",
    },
    "stream_other": {   # a fourth, unrelated subject from the same sender
        "id": "TEST_stream_4",
        "from": "Streamly <info@streamly.example>", "display": "Streamly",
        "subject": "Completely different wording here",
        "body": "Nothing in common with the earlier emails at all.",
    },
}


def make_msg(sample):
    """A real email.message.Message carrying the From header (what classify.py passes along)."""
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = sample["from"], "me@example.test", sample["subject"]
    m.set_content(sample["body"])
    return m


def enqueue_sample(sample, wrong_category="MARKETING", confidence=0.4):
    """Put a sample into the review queue exactly the way a flagged email arrives."""
    from gmail.review_queue import ReviewQueue
    ReviewQueue.enqueue(
        {"id": sample["id"], "sender": sample["display"], "subject": sample["subject"],
         "primary_category": wrong_category, "msg": make_msg(sample), "confidence": confidence},
        account_email="me@example.test", reason="low confidence", body=sample["body"],
    )


def correct(sample, from_category, to_category):
    """Simulate: email flagged as `from_category`, user taps `to_category` in Telegram."""
    from gmail.review_queue import ReviewQueue
    enqueue_sample(sample, wrong_category=from_category)
    return ReviewQueue.resolve_with_result(sample["id"], corrected_category=to_category)


def apply_to(sample):
    """What classify.py does for an incoming email: ask the user-rule store first."""
    from learning.graph_integration import check_user_rules
    return check_user_rules(sample["display"], sample["subject"], sample["body"], raw_sender=sample["from"])
