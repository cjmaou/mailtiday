from __future__ import annotations

from types import SimpleNamespace
import threading
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from gmail import account_manager
from gmail.settings import Settings


@pytest.fixture
def manager(monkeypatch):
    client = Mock(email="test@example.com")
    monkeypatch.setattr(account_manager, "get_gmail_clients", Mock(return_value=[client]))
    return account_manager.GmailAccountManager(
        settings=SimpleNamespace(email_check_interval=60),
    )


@pytest.mark.parametrize("first_result", [
    {"status": "success"},
    {"status": "connection_failed"},
    RuntimeError("connection lost"),
])
def test_polls_again_without_notifications_after_success_or_failure(manager, monkeypatch, first_result):
    thread = Mock()
    thread_factory = Mock(return_value=thread)
    monkeypatch.setattr(account_manager.threading, "Thread", thread_factory)
    manager._poll_stop = Mock()
    manager._poll_stop.wait.side_effect = [False, False, True]
    manager.process_pending_emails = Mock(side_effect=[first_result, {"status": "success"}])
    manager.settings.email_check_interval = 90

    manager.start_polling()
    thread_factory.call_args.kwargs["target"]()

    assert manager.process_pending_emails.call_count == 2
    assert [call.args for call in manager._poll_stop.wait.call_args_list] == [(90,), (90,), (90,)]
    manager.clients["test@example.com"].idle_once.assert_not_called()


def test_start_is_idempotent_and_stop_interrupts_interval(manager):
    manager.process_pending_emails = Mock()
    manager.settings.email_check_interval = 3600
    manager.start_polling()
    try:
        original_thread = manager._poll_thread
        assert original_thread.is_alive()
        manager.start_polling()
        assert manager._poll_thread is original_thread
    finally:
        manager.stop_polling()

    assert not original_thread.is_alive()
    manager.process_pending_emails.assert_not_called()
    manager.clients["test@example.com"].stop.assert_called_once()


def test_polling_processes_all_accounts_without_callbacks(manager, monkeypatch):
    second_client = Mock(email="second@example.com")
    manager.clients[second_client.email] = second_client
    manager.llm_client = Mock()
    monkeypatch.setattr(manager, "_heal_corrupted_trackers", Mock())
    from utils.license import License
    monkeypatch.setattr(account_manager, "get_license", lambda: License(True, "pro", "", max_accounts=None))
    monkeypatch.setattr(account_manager.ReviewQueue, "record_decisions", Mock())
    orchestrator = Mock()
    orchestrator.run.return_value = {"status": "success", "scanned": 1}
    factory = Mock(return_value=orchestrator)
    monkeypatch.setattr(account_manager, "UnifiedGmailAPI", factory)

    result = manager.process_pending_emails()

    assert result["status"] == "success"
    assert result["scanned"] == 2
    assert set(result["accounts"]) == set(manager.clients)
    assert [call.kwargs["gmail_agent"]._client for call in factory.call_args_list] == list(manager.clients.values())
    for client in manager.clients.values():
        client.ensure_connected.assert_called_once()


def test_provider_qualified_accounts_with_same_email_are_processed_separately(monkeypatch):
    gmail = Mock(email="same@example.com")
    imap = Mock(email="same@example.com", account_key="imap:same@example.com")
    monkeypatch.setattr(account_manager, "get_gmail_clients", Mock(return_value=[gmail, imap]))
    manager = account_manager.GmailAccountManager(settings=SimpleNamespace(email_check_interval=60), llm_client=Mock())
    monkeypatch.setattr(manager, "_heal_corrupted_trackers", Mock())
    from utils.license import License
    monkeypatch.setattr(account_manager, "get_license", lambda: License(True, "pro", "", max_accounts=None))
    record = Mock()
    monkeypatch.setattr(account_manager.ReviewQueue, "record_decisions", record)
    graph = Mock()
    graph.run.return_value = {"status": "success", "scanned": 1}
    factory = Mock(return_value=graph)
    monkeypatch.setattr(account_manager, "UnifiedGmailAPI", factory)

    result = manager.process_pending_emails()

    assert set(result["accounts"]) == {"same@example.com", "imap:same@example.com"}
    assert result["scanned"] == 2
    assert [call.args[0] for call in record.call_args_list] == ["same@example.com", "imap:same@example.com"]
    assert [call.kwargs["gmail_agent"].email for call in factory.call_args_list] == [
        "same@example.com", "imap:same@example.com",
    ]


def test_duplicate_account_identity_is_rejected(monkeypatch):
    first = Mock(email="same@example.com")
    second = Mock(email="same@example.com")
    monkeypatch.setattr(account_manager, "get_gmail_clients", Mock(return_value=[first, second]))
    with pytest.raises(ValueError, match="Duplicate mailbox"):
        account_manager.GmailAccountManager(settings=SimpleNamespace(email_check_interval=60))


def test_overlapping_scans_on_same_profile_are_not_run_twice(manager, monkeypatch, tmp_path):
    monkeypatch.setattr(account_manager, "resolve_data_dir", lambda: tmp_path)
    started, finish = threading.Event(), threading.Event()

    def scan(_limit):
        started.set()
        assert finish.wait(5)
        return {"status": "success"}

    monkeypatch.setattr(manager, "_process_pending_emails", scan)
    result = []
    thread = threading.Thread(target=lambda: result.append(manager.process_pending_emails()))
    thread.start()
    try:
        assert started.wait(5)
        assert manager.process_pending_emails()["status"] == "skipped"
    finally:
        finish.set()
        thread.join(timeout=5)
    assert not thread.is_alive()
    assert result == [{"status": "success"}]


@pytest.mark.parametrize("reason", ["The 30-day trial has ended.", "Trial storage is unavailable."])
def test_blocked_scan_reports_why_no_mail_or_ai_was_processed(manager, monkeypatch, reason):
    from utils.license import License

    print("TEST: A configured mailbox scan is blocked before fetching or AI inference.")
    print("EXPECTED: The result and operational warning explain the license/quota blocker.")
    license_ = License(False, "trial", reason)
    monkeypatch.setattr(account_manager, "get_license", lambda: license_)
    graph = Mock()
    monkeypatch.setattr(account_manager, "UnifiedGmailAPI", graph)
    warning = Mock()
    monkeypatch.setattr(account_manager.logger, "warning", warning)
    monkeypatch.setattr(manager, "_heal_corrupted_trackers", Mock())
    manager.llm_client = Mock()

    result = manager.process_pending_emails()

    assert result["status"] != "success"
    assert result["scanned"] == 0
    assert reason in result["message"]
    assert any(reason in str(call.args) for call in warning.call_args_list)
    graph.assert_not_called()
    manager.clients["test@example.com"].ensure_connected.assert_not_called()
    print("RESULT: The blocker is visible; no mailbox fetch or AI call occurred.")


def test_interval_defaults_to_one_minute_and_accepts_environment_override(monkeypatch):
    monkeypatch.delenv("EMAIL_CHECK_INTERVAL", raising=False)
    assert Settings(_env_file=None).email_check_interval == 60
    monkeypatch.setenv("EMAIL_CHECK_INTERVAL", "120")
    assert Settings(_env_file=None).email_check_interval == 120


@pytest.mark.parametrize("value", ["0", "-1", "invalid"])
def test_interval_rejects_invalid_values(monkeypatch, value):
    monkeypatch.setenv("EMAIL_CHECK_INTERVAL", value)
    with pytest.raises(ValidationError, match="email_check_interval"):
        Settings(_env_file=None)
