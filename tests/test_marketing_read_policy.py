from email.message import Message
from types import SimpleNamespace

import pytest

from gmail.safety import evaluate_read, enforce_read_policy, mark_read_block_reason
from gmail.unimportant import create_unimportant_node


@pytest.mark.parametrize("sender", [
    "Calgary Co-op <no-reply@links.mycalgarycoop.com>",
    "MyChart <portal@ahs.ca>",
    "CRA <noreply@cra-arc.gc.ca>",
])
@pytest.mark.parametrize("confidence", [None, 0.1, 0.9])
def test_marketing_always_read_through_policy_and_mailbox(sender, confidence):
    msg = Message()
    msg["From"], msg["Subject"] = sender, "Prescriptions, test results and tax notices"
    item = {
        "id": "42", "msg": msg, "primary_category": "MARKETING", "action": "keep",
        "confidence": confidence, "needs_review": True, "review_reason": "old override",
    }
    assert evaluate_read(item).allowed
    assert mark_read_block_reason(msg, item) is None
    assert enforce_read_policy(item) is False
    assert item["action"] == "read" and not item["needs_review"]
    read = []
    agent = SimpleNamespace(service=SimpleNamespace(mark_as_read=lambda mid: read.append(mid) or True))
    result = create_unimportant_node(agent)({"classified": [item]})
    assert result["marked_read_count"] == 1 and read == ["42"]


@pytest.mark.parametrize("category", ["HEALTHCARE", "FINANCE_TAX", "OTHER", "ACCOUNT_SECURITY"])
def test_other_categories_still_protected(category):
    item = {"primary_category": category, "sender": "MyChart <portal@ahs.ca>",
            "subject": "Prescription ready", "action": "read", "confidence": 1.0}
    assert not evaluate_read(item).allowed
    assert enforce_read_policy(item)
    assert item["action"] == "keep"


def test_imap_adapter_reads_legacy_marketing_keep():
    from gmail.gmail_api import GmailAPI
    read = []
    api = GmailAPI(SimpleNamespace(mark_as_read=lambda mid: read.append(mid)))
    result = api.apply_classification([{
        "id": "42", "primary_category": "MARKETING", "action": "keep",
        "sender": "MyChart <portal@ahs.ca>", "subject": "Prescription ready",
    }])
    assert read == [42] and result["marked_read"] == 1


def test_oauth_adapter_reads_legacy_marketing_keep(tmp_path):
    from gmail.gmail_agent import GmailAPI
    modified = []
    client = SimpleNamespace(modify_message=lambda mid, remove_labels: modified.append((mid, remove_labels)))
    api = GmailAPI(SimpleNamespace(
        receipts_dir=str(tmp_path / "receipts"), gmail_sender_cache=str(tmp_path / "cache.json")
    ), client)
    msg = Message()
    msg["From"] = "MyChart <portal@ahs.ca>"
    api.apply_classification([{
        "id": "42", "msg": msg, "primary_category": "MARKETING",
        "category": "marketing", "action": "keep", "subject": "Prescription ready",
    }])
    assert modified == [("42", ["UNREAD"])]
