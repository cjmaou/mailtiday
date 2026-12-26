import asyncio
from datetime import datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

pytest.importorskip("telegram")

from gmail import account_manager
from gmail.review_queue import ReviewQueue
from telegram_agent import TelegramAgent


def make_agent():
    agent = TelegramAgent.__new__(TelegramAgent)
    agent.settings = SimpleNamespace(telegram_user_id="1")
    agent.gmail_manager = Mock()
    agent.gmail_manager.get_scan_status.return_value = {
        "polling": True,
        "last_scan": {"completed_at": "2026-12-26T10:00:00+00:00", "status": "partial", "scanned": 2},
    }
    agent.master_agent = SimpleNamespace(gmail_manager=agent.gmail_manager)
    agent._safe_send_message = AsyncMock()
    return agent


def update(user_id=1, chat_id=1, chat_type="private"):
    return SimpleNamespace(effective_user=SimpleNamespace(id=user_id),
                           effective_chat=SimpleNamespace(id=chat_id, type=chat_type))


def test_today_reports_all_decisions_and_scan_status_without_scanning(tmp_path, monkeypatch):
    monkeypatch.setattr(ReviewQueue, "get_path", staticmethod(lambda: tmp_path / "q.json"))
    today = datetime.now().date()
    start = datetime.combine(today, time.min).timestamp()
    end = datetime.combine(today + timedelta(days=1), time.min).timestamp()
    ReviewQueue._save({"items": {
        "before": {"flagged_at": start - 1, "subject": "Yesterday"},
        "first": {"flagged_at": start, "sender": "Alice", "subject": "First", "account_email": "alice@example.com", "primary_category": "NEWS", "action": "READ"},
        "last": {"flagged_at": end - 1, "sender": "Bob", "subject": "Last", "status": "pending"},
        "after": {"flagged_at": end, "subject": "Tomorrow"},
    }})
    agent = make_agent()

    asyncio.run(agent.today_command(update(), None))

    texts = [call.args[1] for call in agent._safe_send_message.await_args_list]
    assert "2 email(s)" in texts[0] and "partial" in texts[0] and "Polling active" in texts[0]
    assert "First" in texts[1] and "Last" in texts[1] and "Needs review" in texts[1]
    assert "Yesterday" not in texts[1] and "Tomorrow" not in texts[1]
    assert "alice@example.com" not in texts[1]
    agent.gmail_manager.process_all.assert_not_called()


@pytest.mark.parametrize("telegram_update,configured", [
    (update(user_id=2), "1"),
    (update(chat_type="group", chat_id=-1), "1"),
    (update(chat_id=2), "1"),
    (update(), ""),
])
def test_today_never_reads_mail_for_unauthorized_requests(monkeypatch, telegram_update, configured):
    agent = make_agent()
    agent.settings.telegram_user_id = configured
    read = Mock()
    monkeypatch.setattr(ReviewQueue, "list_processed_between", read)
    asyncio.run(agent.today_command(telegram_update, None))
    read.assert_not_called()
    agent.gmail_manager.get_scan_status.assert_not_called()


def test_today_empty_and_no_scan(monkeypatch):
    agent = make_agent()
    agent.gmail_manager.get_scan_status.return_value = {"polling": False, "last_scan": None}
    monkeypatch.setattr(ReviewQueue, "list_processed_between", lambda start, end: [])
    asyncio.run(agent.today_command(update(), None))
    text = agent._safe_send_message.await_args.args[1]
    assert "0 email(s)" in text and "No scan completed" in text and "Polling inactive" in text


def test_email_report_chunks_respect_utf16_limit():
    agent = make_agent()
    items = [{"sender": "😀" * 40, "subject": "😀" * 60, "reason": "😀" * 100} for _ in range(50)]
    chunks = agent._build_email_detail_report(items)
    assert len(chunks) > 1
    assert all(len(chunk.encode("utf-16-le")) // 2 <= 3500 for chunk in chunks)


def test_scan_status_tracks_success_and_exceptions(tmp_path, monkeypatch):
    monkeypatch.setattr(account_manager, "get_gmail_clients", lambda **kwargs: [])
    monkeypatch.setattr(account_manager, "resolve_data_dir", lambda: tmp_path)
    manager = account_manager.GmailAccountManager(settings=SimpleNamespace(email_check_interval=60))
    manager._process_pending_emails = Mock(return_value={"status": "partial", "scanned": 3})
    assert manager.get_scan_status()["last_scan"] is None
    manager.process_all()
    assert manager.get_scan_status()["last_scan"]["status"] == "partial"
    assert manager.get_scan_status()["last_scan"]["scanned"] == 3
    manager._process_pending_emails.side_effect = RuntimeError("private details")
    with pytest.raises(RuntimeError):
        manager.process_all()
    last = manager.get_scan_status()["last_scan"]
    assert last["status"] == "error" and "private details" not in str(last)