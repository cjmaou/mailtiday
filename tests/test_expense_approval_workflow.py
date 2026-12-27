import asyncio
import json
import time
from email.message import EmailMessage
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from gmail.collect import collect_results
from gmail.action import EmailActionExecutor
from gmail.generate import create_generate_node
from gmail.generate_gate import GenerateGate
from gmail.review_queue import ReviewQueue


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(ReviewQueue, "get_path", staticmethod(lambda: tmp_path / "queue.json"))
    license = SimpleNamespace(allows=lambda _: True)
    monkeypatch.setattr("gmail.generate.get_license", lambda: license)
    monkeypatch.setattr("gmail.expense_approval.get_license", lambda: license)
    return SimpleNamespace(receipts_dir=tmp_path / "receipts")


def item(mid="123", dmarc="pass"):
    msg = EmailMessage()
    msg["From"] = "Shop <receipts@example.com>"
    msg["Subject"] = "Purchase receipt"
    msg["Authentication-Results"] = f"mx.google.com; dmarc={dmarc} header.from=example.com"
    msg.set_content("Purchase at Coffee House, total $12.50.")
    return {"id": mid, "msg": msg, "subject": "Purchase receipt", "sender": "Shop",
            "primary_category": "FINANCE_EXPENSE", "category": "finance_expense",
            "action": "generate", "amount": 12.5, "vendor": "Coffee House",
            "date": "2025-01-02", "card_last4": "1234", "confidence": 0.99}


def test_gate_precedes_writes_and_approval_enables_next_purchase(env):
    agent = SimpleNamespace(email="me@example.com")
    first = item()
    generate = create_generate_node(env, agent, None)
    assert generate({"classified": [first]})["receipt_paths"] == []
    assert first["action"] == "keep" and "first-time approval" in first["review_reason"]
    assert not list(env.receipts_dir.glob("*.json"))
    row = collect_results({"classified": [first]})["processed_emails"][0]
    ReviewQueue.record_decisions(agent.email, [row])
    result = ReviewQueue.approve_expense("123", env)
    receipt = json.loads(open(result["path"], encoding="utf-8").read())
    assert receipt["amount"] == 12.5 and receipt["vendor"] == "Coffee House"
    assert receipt["metadata"]["emailId"] == "123"
    assert receipt["metadata"]["extractionMethod"] == "human_approved"
    assert ReviewQueue.get("123")["status"] == "resolved"
    assert ReviewQueue.approve_expense("123", env)["already_saved"]
    assert len(list(env.receipts_dir.glob("*.json"))) == 1
    followup = item("124")
    followup["amount"] = 13.5
    followup["msg"].set_content("Purchase at Coffee House, total $13.50.")
    assert len(generate({"classified": [followup]})["receipt_paths"]) == 1
    retry = item()
    assert not generate({"classified": [retry]})["receipt_paths"]
    assert retry["receipt_saved"] is True
    assert len(list(env.receipts_dir.glob("*.json"))) == 2


def test_unverified_sender_approval_does_not_teach_trust(env):
    first = item(dmarc="fail")
    create_generate_node(env, SimpleNamespace(email="me@example.com"), None)({"classified": [first]})
    row = collect_results({"classified": [first]})["processed_emails"][0]
    ReviewQueue.record_decisions("me@example.com", [row])
    ReviewQueue.approve_expense("123", env)
    assert not GenerateGate(account_id="me@example.com")._memory.read("trust")


def test_unsaved_generation_is_held_without_fallback_receipt(env):
    class Mailbox:
        def mark_as_read(self, *args, **kwargs):
            pytest.fail("unsaved purchase must not be marked read")
    first = item()
    first["_generate_gate_checked"] = True
    first["receipt_status"] = "not saved: no valid amount"
    EmailActionExecutor(Mailbox(), env.receipts_dir).execute([first])
    assert first["action"] == "keep" and first["needs_review"]
    assert not list(env.receipts_dir.glob("*.json"))


def test_approval_missing_amount_or_license_does_not_resolve(env, monkeypatch):
    first = item()
    first.update(needs_review=True, review_reason="generate_gate: amount missing or over the limit", amount=0)
    ReviewQueue.record_decisions("me@example.com", collect_results({"classified": [first]})["processed_emails"])
    with pytest.raises(ValueError, match="Amount"):
        ReviewQueue.approve_expense("123", env)
    assert ReviewQueue.get("123")["status"] == "pending"
    monkeypatch.setattr("gmail.expense_approval.get_license", lambda: SimpleNamespace(allows=lambda _: False))
    with pytest.raises(ValueError, match="license"):
        ReviewQueue.approve_expense("123", env)
    assert not list(env.receipts_dir.glob("*.json"))


def test_existing_legacy_receipt_not_duplicated(env):
    env.receipts_dir.mkdir()
    (env.receipts_dir / "old.json").write_text(json.dumps({"metadata": {"emailId": "123"}}))
    first = item()
    first.update(needs_review=True, review_reason="generate_gate: needs first-time approval")
    ReviewQueue.record_decisions("me@example.com", collect_results({"classified": [first]})["processed_emails"])
    assert ReviewQueue.approve_expense("123", env)["already_saved"]
    assert len(list(env.receipts_dir.glob("*.json"))) == 1


def test_save_failure_keeps_review_pending(env, monkeypatch):
    first = item()
    first.update(needs_review=True, review_reason="generate_gate: needs first-time approval")
    ReviewQueue.record_decisions("me@example.com", collect_results({"classified": [first]})["processed_emails"])
    def fail(*args):
        raise OSError("disk full")
    monkeypatch.setattr("gmail.generate.CategoryValidationHandler._generate_receipt", fail)
    with pytest.raises(OSError, match="disk full"):
        ReviewQueue.approve_expense("123", env)
    assert ReviewQueue.get("123")["status"] == "pending"
    assert not GenerateGate(account_id="me@example.com")._memory.read("trust")


def test_account_scopes_keep_same_message_id_separate(env):
    first = item()
    first.update(needs_review=True, review_reason="generate_gate: needs first-time approval")
    row = collect_results({"classified": [first]})["processed_emails"][0]
    ReviewQueue.record_decisions("a@example.com", [row])
    ReviewQueue.record_decisions("b@example.com", [row])
    ids = {x["account_email"]: x["message_id"] for x in ReviewQueue.list_pending()}
    ReviewQueue.approve_expense(ids["a@example.com"], env)
    ReviewQueue.approve_expense(ids["b@example.com"], env)
    assert len(list(env.receipts_dir.glob("*.json"))) == 2
    assert GenerateGate(account_id="a@example.com")._memory.read("trust")
    assert GenerateGate(account_id="b@example.com")._memory.read("trust")


def test_telegram_expense_button_reports_success(env):
    pytest.importorskip("telegram")
    from telegram_agent import TelegramAgent
    agent = TelegramAgent.__new__(TelegramAgent)
    agent.settings = env
    agent.settings.telegram_user_id = "1"
    first = item()
    first.update(needs_review=True, review_reason="generate_gate: needs first-time approval")
    ReviewQueue.record_decisions("me@example.com", collect_results({"classified": [first]})["processed_emails"])
    markup = agent._review_item_keyboard("123", expense=True)
    assert any(b.callback_data == "rv|expense|123" for row in markup.inline_keyboard for b in row)
    class Query:
        data = "rv|expense|123"
        from_user = SimpleNamespace(id=1)
        message = SimpleNamespace(text="Purchase", reply_markup=markup)
        text = ""
        async def answer(self, *args, **kwargs):
            pass
        async def edit_message_text(self, text, **kwargs):
            self.text = text
    query = Query()
    asyncio.run(agent.handle_review_callback(SimpleNamespace(callback_query=query), None))
    assert "Expense receipt saved" in query.text
    assert ReviewQueue.get("123")["receipt_saved"] is True


def test_confirming_category_keeps_expense_pending_until_approved(env):
    pytest.importorskip("telegram")
    from telegram_agent import TelegramAgent
    agent = TelegramAgent.__new__(TelegramAgent)
    agent.settings = env
    env.telegram_user_id = "1"
    first = item()
    first.update(needs_review=True, review_reason="generate_gate: needs first-time approval")
    ReviewQueue.record_decisions("me@example.com", collect_results({"classified": [first]})["processed_emails"])

    class Query:
        data = "rv|confirm|123"
        from_user = SimpleNamespace(id=1)
        message = SimpleNamespace(text="Purchase", reply_markup=agent._review_item_keyboard("123", expense=True))
        text = ""
        markup = None
        async def answer(self, *args, **kwargs):
            pass
        async def edit_message_text(self, text, **kwargs):
            self.text = text
            self.markup = kwargs.get("reply_markup")

    query = Query()
    asyncio.run(agent.handle_review_callback(SimpleNamespace(callback_query=query), None))
    assert "expense not yet saved" in query.text
    assert any(b.callback_data == "rv|expense|123" for row in query.markup.inline_keyboard for b in row)
    assert ReviewQueue.get("123")["status"] == "pending"
    assert [row["message_id"] for row in ReviewQueue.list_pending()] == ["123"]
    assert not list(env.receipts_dir.glob("*.json"))
    query.data = "rv|expense|123"
    asyncio.run(agent.handle_review_callback(SimpleNamespace(callback_query=query), None))
    assert "Expense receipt saved" in query.text
    assert ReviewQueue.list_pending() == []


def test_old_resolved_purchase_reappears_and_survives_rescan_and_pruning(env):
    first = item()
    first.update(needs_review=True, review_reason="generate_gate: needs first-time approval")
    row = collect_results({"classified": [first]})["processed_emails"][0]
    ReviewQueue.record_decisions("me@example.com", [row])
    data = ReviewQueue._load()
    data["items"]["123"].update(status="resolved", resolved_at=int(time.time()) - 90 * 86400, body="")
    ReviewQueue._save(data)
    assert [entry["message_id"] for entry in ReviewQueue.list_pending()] == ["123"]
    assert ReviewQueue.record_decisions("me@example.com", [{**row, "amount": 0}]) == 0
    ReviewQueue.record_decisions("me@example.com", [{"id": "other", "primary_category": "OTHER"}])
    assert ReviewQueue.get("123")["amount"] == 12.5
    assert ReviewQueue.approve_expense("123", env)["already_saved"] is False
    assert ReviewQueue.list_pending() == []


def test_review_second_page_is_reachable(env):
    pytest.importorskip("telegram")
    from telegram_agent import TelegramAgent
    bot = TelegramAgent.__new__(TelegramAgent)
    bot.settings = env
    env.telegram_user_id = ""
    bot._message_ids = set()
    bot._safe_send_message = AsyncMock()
    bot._verify_category = lambda entry: {"status": "ok", "note": "verified", "suggested": None}
    rows = []
    for index in range(12):
        first = item(str(index))
        first.update(needs_review=True, review_reason="generate_gate: needs first-time approval")
        rows.extend(collect_results({"classified": [first]})["processed_emails"])
    ReviewQueue.record_decisions("me@example.com", rows)
    message = SimpleNamespace(reply_text=AsyncMock(return_value=SimpleNamespace(message_id=1)))
    asyncio.run(bot.review_command(SimpleNamespace(message=message), SimpleNamespace(args=["2"])))
    assert message.reply_text.await_count == 2
    assert "page 2/2" in bot._safe_send_message.await_args_list[0].args[1]


def test_correcting_to_purchase_leaves_expense_pending(env, monkeypatch):
    monkeypatch.setattr("gmail.review_queue.apply_correction_to_rule_store", lambda **kw: {
        "ok": True, "rule_id": "rule", "summary": "purchase", "reason": ""})
    first = item()
    first.update(primary_category="OTHER", category="other", needs_review=True)
    ReviewQueue.record_decisions("me@example.com", collect_results({"classified": [first]})["processed_emails"])
    result = ReviewQueue.resolve_with_result("123", corrected_category="FINANCE_EXPENSE")
    assert result["expense_pending"] is True
    assert ReviewQueue.get("123")["status"] == "pending"
    assert ReviewQueue.approve_expense("123", env)["already_saved"] is False


def test_telegram_category_correction_keeps_approval_button(env, monkeypatch):
    pytest.importorskip("telegram")
    from telegram_agent import TelegramAgent
    agent = TelegramAgent.__new__(TelegramAgent)
    agent.settings = env
    env.telegram_user_id = "1"
    monkeypatch.setattr(agent, "_category_names", lambda: ["FINANCE_EXPENSE", "OTHER"])
    monkeypatch.setattr("gmail.review_queue.apply_correction_to_rule_store", lambda **kw: {
        "ok": True, "rule_id": "rule", "summary": "purchase", "reason": ""})
    first = item()
    first.update(primary_category="OTHER", category="other", needs_review=True)
    ReviewQueue.record_decisions("me@example.com", collect_results({"classified": [first]})["processed_emails"])
    class Query:
        data = "rv|cat|123|FINANCE_EXPENSE"
        from_user = SimpleNamespace(id=1)
        message = SimpleNamespace(text="Purchase", reply_markup=None)
        async def answer(self, *args, **kwargs):
            pass
        async def edit_message_text(self, text, **kwargs):
            self.text = text
            self.markup = kwargs.get("reply_markup")
    query = Query()
    asyncio.run(agent.handle_review_callback(SimpleNamespace(callback_query=query), None))
    assert "Expense not yet saved" in query.text
    assert any(b.callback_data == "rv|expense|123" for row in query.markup.inline_keyboard for b in row)
    assert ReviewQueue.get("123")["status"] == "pending"


def test_saved_expense_category_confirmation_does_not_reopen(env):
    first = item()
    first.update(receipt_saved=True, needs_review=True)
    ReviewQueue.record_decisions("me@example.com", collect_results({"classified": [first]})["processed_emails"])
    result = ReviewQueue.resolve_with_result("123")
    assert not result["expense_pending"]
    assert ReviewQueue.list_pending() == []