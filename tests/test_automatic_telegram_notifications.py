from __future__ import annotations

import asyncio
import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

import main
from gmail import account_manager
from utils import telegram_scan_notification as notification


@pytest.fixture
def scan():
    return {
        "status": "success", "scanned": 2, "receipts_saved": 1,
        "expenses_total": 12.5,
        "accounts": {"account": {"status": "success"}},
        "processed_emails": [
            {"sender": "Alice", "subject": "Receipt", "account": "a***@example.com",
             "category": "FINANCE_EXPENSE", "action": "GENERATE", "receipt_saved": True,
             "marked_read": False, "reason": "A purchase", "amount": 12.5},
            {"sender": "Bob", "subject": "News", "action": "READ"},
        ],
    }


def test_report_sends_summary_and_truthful_details_to_only_configured_user(scan):
    transport = Mock(return_value=True)
    notify = notification.TelegramScanNotifier("test-token", "12345", transport)

    assert notify(scan, "startup") is True
    assert len(transport.call_args_list) == 2
    assert all(call.args[:2] == ("test-token", "12345") for call in transport.call_args_list)
    summary, details = [call.args[2] for call in transport.call_args_list]
    first, second = details.split("\n\n")
    assert all(text in summary for text in ("startup", "Emails scanned: 2", "Receipts saved: 1", "12.5"))
    assert all(text in first for text in ("Alice", "Receipt", "FINANCE_EXPENSE", "GENERATE",
                                          "Receipt status: saved", "Read status: unread"))
    assert "Receipt status: unknown" in second
    assert "Read status: unknown" in second  # READ is an action, not confirmation


@pytest.mark.parametrize("result", [None, {}, {"scanned": 0}, {"scanned": -1}, {"status": "skipped"}])
def test_no_delivery_for_empty_or_skipped_scan(result):
    transport = Mock()
    assert not notification.TelegramScanNotifier("token", "123", transport)(result, "polling")
    transport.assert_not_called()


@pytest.mark.parametrize("token,user_id", [("", "123"), ("token", ""), ("token", "@someone"),
                                           ("token", "-123"), ("token", "1,2")])
def test_missing_or_invalid_recipient_never_sends(scan, token, user_id, caplog):
    transport = Mock()
    assert not notification.TelegramScanNotifier(token, user_id, transport)(scan, "startup")
    transport.assert_not_called()
    assert "not sent" in caplog.text


def test_partial_results_and_missing_details_are_not_reported_as_success(scan):
    scan.update(accounts={"one": {"status": "success"}, "two": {"status": "connection_failed"}},
                processed_emails=[])
    transport = Mock(return_value=True)
    assert notification.TelegramScanNotifier("token", "123", transport)(scan, "polling")
    assert "Scan status: partial" in transport.call_args_list[0].args[2]
    assert "not available" in transport.call_args_list[1].args[2]


@pytest.mark.parametrize("failure", [False, RuntimeError("https://api.telegram.org/botSECRET/sendMessage")])
def test_delivery_failure_stops_and_never_logs_token_or_success(scan, failure, caplog):
    transport = Mock(side_effect=[True, failure, True])
    with caplog.at_level(logging.INFO):
        assert not notification.TelegramScanNotifier("SECRET", "123", transport)(scan, "polling")
    assert transport.call_count == 2
    assert "failed after 1 message" in caplog.text
    assert "SECRET" not in caplog.text
    assert "delivered" not in caplog.text


def test_long_unicode_details_are_split_without_truncation(scan):
    scan["processed_emails"] = [{"subject": "😀" * 4000}]
    transport = Mock(return_value=True)
    assert notification.TelegramScanNotifier("token", "123", transport)(scan, "polling")
    messages = [call.args[2] for call in transport.call_args_list]
    assert all(len(message.encode("utf-16-le")) // 2 <= 3500 for message in messages)
    assert "😀" * 4000 in "".join(messages)


@pytest.mark.parametrize("status,body,expected", [
    (200, {"ok": True, "result": {"message_id": 7}}, True),
    (200, {"ok": False, "description": "bad token"}, False),
    (400, {"ok": True, "result": {"message_id": 7}}, False),
    (200, {"ok": True, "result": {}}, False),
])
def test_http_transport_requires_api_confirmation(monkeypatch, status, body, expected):
    response = Mock(status=status)
    response.read.return_value = json.dumps(body).encode()
    connection = Mock()
    connection.getresponse.return_value = response
    factory = Mock(return_value=connection)
    monkeypatch.setattr(notification.http.client, "HTTPSConnection", factory)

    assert notification._send_telegram("SECRET", "123", "hello") is expected
    factory.assert_called_once_with("api.telegram.org", timeout=15)
    args = connection.request.call_args.args
    assert args[0] == "POST" and args[1] == "/botSECRET/sendMessage"
    assert json.loads(args[2]) == {"chat_id": "123", "text": "hello"}
    connection.close.assert_called_once()


def test_manual_and_polling_scans_do_not_notify(monkeypatch, scan):
    monkeypatch.setattr(account_manager, "get_gmail_clients", lambda **kwargs: [])
    manager = account_manager.GmailAccountManager(settings=SimpleNamespace(email_check_interval=60))
    notifier = Mock()
    manager.scan_notifier = notifier
    manager.process_pending_emails = Mock(return_value=scan)
    manager.process_all(50)
    notifier.assert_not_called()

    thread_factory = Mock(return_value=Mock())
    monkeypatch.setattr(account_manager.threading, "Thread", thread_factory)
    manager._poll_stop = Mock()
    manager._poll_stop.wait.side_effect = [False, True]
    manager.start_polling()
    thread_factory.call_args.kwargs["target"]()
    notifier.assert_not_called()
    assert manager.process_pending_emails.call_count == 2


def test_manual_telegram_sweep_uses_only_existing_reply_path(monkeypatch, scan):
    from telegram_agent import TelegramAgent

    monkeypatch.setattr(account_manager, "get_gmail_clients", lambda **kwargs: [])
    manager = account_manager.GmailAccountManager(settings=SimpleNamespace(email_check_interval=60))
    manager.process_pending_emails = Mock(return_value=scan)
    manager.scan_notifier = Mock()
    agent = TelegramAgent.__new__(TelegramAgent)
    agent._safe_send_message = AsyncMock(return_value=True)
    agent._send_audio_summary = AsyncMock()
    agent._sweep_running = True

    asyncio.run(agent._run_background_email_sweep(Mock(), manager))

    manager.scan_notifier.assert_not_called()
    assert agent._safe_send_message.await_count >= 2
    assert agent._sweep_running is False


def test_polling_continues_without_automatic_notifications(monkeypatch, scan):
    monkeypatch.setattr(account_manager, "get_gmail_clients", lambda **kwargs: [])
    manager = account_manager.GmailAccountManager(settings=SimpleNamespace(email_check_interval=60))
    manager.process_pending_emails = Mock(return_value=scan)
    manager.scan_notifier = Mock(side_effect=RuntimeError("SECRET"))
    thread_factory = Mock(return_value=Mock())
    monkeypatch.setattr(account_manager.threading, "Thread", thread_factory)
    manager._poll_stop = Mock()
    manager._poll_stop.wait.side_effect = [False, False, True]
    manager.start_polling()
    thread_factory.call_args.kwargs["target"]()
    assert manager.process_pending_emails.call_count == 2
    manager.scan_notifier.assert_not_called()


def test_startup_scans_without_telegram_notification(monkeypatch, scan):
    from utils import env_loader, profile_lifecycle, runtime_paths, secrets_vault, logging_setup, license as license_module
    import master_orchestrator
    import gmail.settings

    settings = SimpleNamespace(telegram_token="", telegram_user_id="", log_file="unused.log")
    manager = Mock()
    manager.process_all.return_value = scan
    notifications = Mock()
    notifier_factory = Mock(return_value=notifications)
    monkeypatch.setattr(notification, "TelegramScanNotifier", notifier_factory)
    monkeypatch.setattr(env_loader, "load_project_env", Mock())
    monkeypatch.setattr(runtime_paths, "resolve_data_dir", Mock())
    monkeypatch.setattr(profile_lifecycle, "ensure_profile_access", Mock())
    monkeypatch.setattr(gmail.settings, "get_settings", lambda: settings)
    monkeypatch.setattr(main, "_configure_logging", Mock())
    monkeypatch.setattr(logging_setup, "setup_logging", Mock(return_value="unused.log"))
    monkeypatch.setattr(main, "_acquire_single_instance_lock", Mock())
    monkeypatch.setattr(main, "is_compiled_release", lambda: False)
    monkeypatch.setattr(main, "source_trace_enabled", lambda: False)
    monkeypatch.setattr(license_module, "get_license", lambda: SimpleNamespace(
        licensed=False, local_trial=False, reason="test"))
    monkeypatch.setattr(master_orchestrator, "MasterOrchestrator", lambda settings: SimpleNamespace(gmail_manager=manager))
    monkeypatch.setattr(secrets_vault, "get_secret", lambda key: {"TELEGRAM_BOT_TOKEN": "token", "TELEGRAM_USER_ID": "123"}[key])
    monkeypatch.setattr(main.threading, "Thread", Mock(return_value=Mock()))
    monkeypatch.setattr(main.signal, "signal", Mock())
    monkeypatch.setattr(main.time, "sleep", Mock(side_effect=KeyboardInterrupt))

    main.main()

    notifier_factory.assert_not_called()
    manager.process_all.assert_called_once_with(50)
    manager.notify_automatic_scan.assert_not_called()
    notifications.assert_not_called()
    manager.start_polling.assert_called_once()