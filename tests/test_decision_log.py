from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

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


def test_resolved_item_can_be_corrected_again_including_back_to_original(monkeypatch):
    applied = []
    monkeypatch.setattr(
        "gmail.review_queue.apply_correction_to_rule_store",
        lambda **kwargs: applied.append(kwargs["corrected_category"]) or {
            "ok": True, "rule_id": f"rule-{len(applied)}", "summary": "saved", "reason": "",
        },
    )
    ReviewQueue.record_decisions("a@x.com", [_item("1", "GENERATE", category="FINANCE_TRANSACTION")])

    assert ReviewQueue.resolve_with_result("1", corrected_category="PROMOTION")["rule_created"]
    assert ReviewQueue.resolve_with_result("1", corrected_category="FINANCE_TRANSACTION")["rule_created"]
    assert ReviewQueue.get("1")["corrected_category"] == "FINANCE_TRANSACTION"
    assert applied == ["PROMOTION", "FINANCE_TRANSACTION"]


def test_pending_entry_not_overwritten_by_relog():
    ReviewQueue.record_decisions("a@x.com", [_item("1", needs_review=True)])
    assert ReviewQueue.record_decisions("a@x.com", [_item("1")]) == 0
    assert ReviewQueue.get("1")["status"] == "pending"


def test_empty_and_idless_items_are_ignored():
    assert ReviewQueue.record_decisions("a@x.com", [{"subject": "x"}]) == 0
    assert ReviewQueue.list_recent() == []


def test_identical_message_ids_in_different_accounts_remain_independent():
    ReviewQueue.record_decisions("a@x.com", [_item("42", needs_review=True)])
    ReviewQueue.record_decisions("b@x.com", [_item("42")])

    rows = ReviewQueue.list_recent()
    assert len(rows) == 2
    by_account = {row["account_email"]: row for row in rows}
    assert by_account["a@x.com"]["status"] == "pending"
    assert by_account["b@x.com"]["status"] == "logged"
    assert by_account["a@x.com"]["message_id"] != by_account["b@x.com"]["message_id"]
    assert len(by_account["b@x.com"]["message_id"]) <= 32

    assert ReviewQueue.record_decisions("b@x.com", [_item("42", category="FINANCE_BILL")]) == 1
    assert len(ReviewQueue.list_recent()) == 2
    assert ReviewQueue.get(by_account["b@x.com"]["message_id"])["primary_category"] == "FINANCE_BILL"
    assert ReviewQueue.get(by_account["a@x.com"]["message_id"])["status"] == "pending"


def test_enqueue_does_not_replace_another_accounts_entry():
    ReviewQueue.record_decisions("a@x.com", [_item("42")])
    ReviewQueue.enqueue(_item("42"), "b@x.com", "needs review")

    rows = ReviewQueue.list_recent()
    assert len(rows) == 2
    by_account = {row["account_email"]: row for row in rows}
    assert by_account["a@x.com"]["status"] == "logged"
    assert by_account["b@x.com"]["status"] == "pending"


def test_concurrent_accounts_do_not_lose_decisions():
    barrier = Barrier(2)

    def record(account):
        barrier.wait()
        return ReviewQueue.record_decisions(account, [_item("42")])

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(record, ["a@x.com", "b@x.com"]))
    assert results == [1, 1]
    assert {row["account_email"] for row in ReviewQueue.list_recent()} == {"a@x.com", "b@x.com"}
