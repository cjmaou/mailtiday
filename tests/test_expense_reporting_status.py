from types import SimpleNamespace
from unittest.mock import Mock
from email.message import EmailMessage

from gmail.collect import collect_results
from gmail.generate import TransactionProcessor


def test_receipt_not_reported_saved_just_because_expense_was_classified():
    item = {"action": "generate", "amount": 12.5, "vendor": "Shop",
            "receipt_saved": False, "receipt_status": "not saved: no license"}
    row = collect_results({"classified": [item]})["processed_emails"][0]
    assert row["receipt_saved"] is False
    assert row["marked_read"] is None
    assert "Receipt not confirmed" in row["todo"]
    assert "Saved receipt" not in row["todo"]


def test_saved_receipt_and_confirmed_read_are_reported():
    item = {"action": "generate", "amount": 12.5, "vendor": "Shop",
            "receipt_saved": True, "receipt_status": "saved", "marked_read": True}
    row = collect_results({"classified": [item]})["processed_emails"][0]
    assert row["receipt_saved"] is True
    assert row["marked_read"] is True
    assert "Receipt saved" in row["todo"] and "marked read" in row["todo"]


def test_expense_missing_amount_stays_unread_and_is_reported(monkeypatch):
    monkeypatch.setattr("gmail.generate.get_license", lambda: SimpleNamespace(allows=lambda _: True))
    read = Mock()
    monkeypatch.setattr("gmail.generate.mark_email_read", read)
    item = {"id": "1", "primary_category": "FINANCE_EXPENSE", "action": "generate", "amount": 0}
    assert TransactionProcessor(SimpleNamespace(service=Mock()), None, None).process_item(item) is None
    read.assert_not_called()
    assert item["receipt_saved"] is False
    assert "no valid amount" in item["receipt_status"]


def test_saved_receipt_with_failed_read_update_is_reported_accurately(monkeypatch, tmp_path):
    monkeypatch.setattr("gmail.generate.get_license", lambda: SimpleNamespace(allows=lambda _: True))
    monkeypatch.setattr("gmail.generate.mark_email_read", lambda *a, **k: False)
    message = EmailMessage()
    message["From"] = "Store <shop@example.com>"
    message["Subject"] = "Your receipt"
    message.set_content("Thank you for your purchase at Starbucks. Total charged $12.50.")
    item = {"id": "1", "msg": message, "primary_category": "FINANCE_EXPENSE", "action": "generate",
            "amount": 12.5, "vendor": "Starbucks", "date": "2026-01-01"}
    processor = TransactionProcessor(SimpleNamespace(service=Mock()), SimpleNamespace(receipts_dir=tmp_path), None)
    assert processor.process_item(item)["amount"] == 12.5
    row = collect_results({"classified": [item]})["processed_emails"][0]
    assert row["receipt_saved"] is True
    assert row["marked_read"] is None
    assert "read status not confirmed" in row["todo"]