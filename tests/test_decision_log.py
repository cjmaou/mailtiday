from __future__ import annotations

import pytest

from gmail.review_queue import ReviewQueue


@pytest.fixture(autouse=True)
def queue_path(tmp_path, monkeypatch):
    monkeypatch.setattr(ReviewQueue, "get_path", staticmethod(lambda: tmp_path / "q.json"))


def _item(i, action="READ", needs_review=False, category="PROMOTION"):
    return {"id": i, "sender": "S", "subject": f"subj {i}", "category": category.lower(),
            "primary_category": category, "action": action, "reason": "r",
            "needs_review": needs_review, "review_reason": "low conf" if needs_review else "",
            "raw_from": "S <s@example.com>", "body": "hello"}


def test_every_action_is_logged_and_uncertain_goes_pending():
    n = ReviewQueue.record_decisions("a@x.com", [_item("1"), _item("2", "KEEP"), _item("3", needs_review=True)])
    assert n == 3
    assert {e["message_id"] for e in ReviewQueue.list_recent()} == {"1", "2", "3"}
    assert [e["message_id"] for e in ReviewQueue.list_pending()] == ["3"]


def test_logged_item_can_be_corrected_and_resolved():
    ReviewQueue.record_decisions("a@x.com", [_item("1", "GENERATE", category="FINANCE_TRANSACTION")])
    res = ReviewQueue.resolve_with_result("1", corrected_category="PROMOTION")
    assert res["ok"]
    assert ReviewQueue.get("1")["status"] == "resolved"


def test_pending_entry_not_overwritten_by_relog():
    ReviewQueue.record_decisions("a@x.com", [_item("1", needs_review=True)])
    assert ReviewQueue.record_decisions("a@x.com", [_item("1")]) == 0
    assert ReviewQueue.get("1")["status"] == "pending"


def test_empty_and_idless_items_are_ignored():
    assert ReviewQueue.record_decisions("a@x.com", [{"subject": "x"}]) == 0
    assert ReviewQueue.list_recent() == []
