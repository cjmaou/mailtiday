from __future__ import annotations

from types import SimpleNamespace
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


@pytest.mark.parametrize("blocked", ["missing_license", "quota_exhausted", "quota_unavailable"])
def test_blocked_scan_reports_why_no_mail_or_ai_was_processed(manager, monkeypatch, blocked):
    from utils.license import License, LicenseError

    print("TEST: A configured mailbox scan is blocked before fetching or AI inference.")
    print("EXPECTED: The result and operational warning explain the license/quota blocker.")
    reason = "No signed license found."
    license_ = License(False, "trial", reason)
    if blocked != "missing_license":
        license_ = License(False, "free", "", free_valid=True)
        reason = "50 emails per day" if blocked == "quota_exhausted" else "Quota vault unavailable"
    monkeypatch.setattr(account_manager, "get_license", lambda: license_)
    quota = Mock(return_value=0)
    if blocked == "quota_unavailable":
        quota.side_effect = LicenseError(reason)
    monkeypatch.setattr(account_manager, "remaining_trial_emails", quota)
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
