"""MasterOrchestrator command registry (replaced the LangGraph StateGraph)."""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import master_orchestrator as mo
from master_orchestrator import MasterOrchestrator


def make(settings=None, gmail_manager=None, credit_card_agent=None):
    orch = MasterOrchestrator.__new__(MasterOrchestrator)
    orch.settings = settings or SimpleNamespace()
    orch.gmail_manager = gmail_manager
    orch.credit_card_agent = credit_card_agent
    orch.processing_history = []
    orch.handlers = orch._build_handlers()
    return orch


class FakeGmail:
    def __init__(self, result=None, exc=None):
        self.result, self.exc, self.calls = result, exc, []
        self.clients = {}

    def process_all(self, max_emails=50):
        self.calls.append(max_emails)
        if self.exc:
            raise self.exc
        return self.result


GMAIL_OK = {"status": "success", "scanned": 3, "accounts": {"a@x": {"marked_read": 2}}}


def test_startup_counts_configured_clients_without_a_list_accounts_method(monkeypatch):
    print("TEST: A Gmail manager has one configured client and no list_accounts method.")
    print("EXPECTED: Both startup summaries report one configured account, not zero active accounts.")
    manager = SimpleNamespace(clients={"test@example.test": Mock()})
    monkeypatch.setattr(mo, "GmailAccountManager", Mock(return_value=manager))
    monkeypatch.setattr(mo, "LLMClient", Mock())
    monkeypatch.setattr(mo, "CreditCardAgent", None)
    monkeypatch.setattr(mo, "AgentScheduler", Mock())
    monkeypatch.setattr(MasterOrchestrator, "_setup_scheduled_tasks", Mock())
    log = Mock()
    monkeypatch.setattr(mo, "logger", log)

    orchestrator = MasterOrchestrator(SimpleNamespace())

    assert orchestrator.gmail_manager is manager
    messages = [call.args[0] % call.args[1:] for call in log.info.call_args_list]
    assert any("(1 configured accounts)" in message for message in messages)
    assert "gmail_manager: True (1 accounts)" in messages
    print("RESULT: Startup counts match the configured clients without implying a connection.")


@pytest.mark.parametrize("command,action", [
    ("receipts", "expenses"), ("process_receipts", "expenses"), ("expenses", "expenses"),
    ("summary", "expense_summary"), ("expense_summary", "expense_summary"),
    ("emails", "gmail"), ("process_emails", "gmail"), ("gmail", "gmail"),
    ("cc", "credit_cards"), ("credit_cards", "credit_cards"), ("process_credit_cards", "credit_cards"),
    ("  GMAIL  ", "gmail"), ("nonsense", None),
])
def test_parse_command_aliases(command, action):
    assert make()._parse_command(command)["action"] == action


@pytest.mark.parametrize("action", ["gmail", "expenses", "expense_summary", "credit_cards"])
def test_registry_has_a_handler_per_action(action):
    assert callable(make().handlers[action])


@pytest.mark.parametrize("alias", ["emails", "gmail", "process_emails"])
def test_gmail_aliases_route_to_gmail_manager(alias):
    gm = FakeGmail(GMAIL_OK)
    out = make(gmail_manager=gm).execute(alias)
    assert out["success"] is True and out["error"] is None
    assert out["result"]["processed"] == 3 and out["result"]["marked_read"] == 2
    assert gm.calls == [50] and out["timestamp"]


@pytest.mark.parametrize("alias", ["cc", "credit_cards", "process_credit_cards"])
def test_credit_card_aliases_route_to_agent(alias):
    agent = SimpleNamespace(process_statements=lambda: {"status": "success", "n": 1})
    out = make(credit_card_agent=agent).execute(alias)
    assert out == {"success": True, "result": {"status": "success", "n": 1}, "error": None,
                   "timestamp": out["timestamp"]}


@pytest.mark.parametrize("alias", ["receipts", "expenses", "process_receipts"])
def test_receipt_aliases_scan_receipts_dir(alias, tmp_path):
    (tmp_path / "a.json").write_text(json.dumps({"amount": 10.5}))
    (tmp_path / "b.json").write_text(json.dumps({"amount": "4.5"}))
    (tmp_path / "bad.json").write_text("not json")
    out = make(SimpleNamespace(receipts_dir=str(tmp_path))).execute(alias)
    assert out["success"] is True
    assert out["result"]["receipt_count"] == 3 and out["result"]["total_amount"] == pytest.approx(15.0)


@pytest.mark.parametrize("alias", ["summary", "expense_summary"])
def test_summary_aliases_use_build_summary(alias, monkeypatch, tmp_path):
    monkeypatch.setattr(mo, "build_summary", lambda d, months_back: {"receipt_count": 2})
    monkeypatch.setattr(mo, "format_for_telegram", lambda s, months: "formatted")
    out = make(SimpleNamespace(receipts_dir=str(tmp_path))).execute(alias)
    assert out["success"] and out["result"]["formatted"] == "formatted"
    assert "2 receipts" in out["result"]["message"]


def test_unknown_command_is_graceful_and_runs_no_handler():
    gm = FakeGmail(GMAIL_OK)
    orch = make(gmail_manager=gm)
    out = orch.execute("do the thing")
    assert out["success"] is True and out["result"] is None and out["error"] is None
    assert gm.calls == []
    assert orch.processing_history[-1]["status"] == "completed"


def test_handler_exception_becomes_failure_result():
    orch = make()
    orch.handlers["gmail"] = lambda state: (_ for _ in ()).throw(RuntimeError("handler blew up"))
    out = orch.execute("gmail")
    assert out["success"] is False and out["result"] is None and "handler blew up" in out["error"]
    assert orch.processing_history[-1] == {
        "timestamp": orch.processing_history[-1]["timestamp"], "command": "gmail",
        "status": "completed", "success": False}


def test_manager_exception_is_reported_not_raised():
    out = make(gmail_manager=FakeGmail(exc=RuntimeError("imap down"))).execute("gmail")
    assert out["success"] is False and "imap down" in out["error"]


def test_gmail_non_success_status_is_an_error_with_result():
    out = make(gmail_manager=FakeGmail({"status": "partial", "scanned": 1, "accounts": {}})).execute("gmail")
    assert out["success"] is False and "partial" in out["error"] and out["result"]["status"] == "partial"


def test_non_dict_manager_result_is_an_error():
    out = make(gmail_manager=FakeGmail("oops")).execute("gmail")
    assert out["success"] is False and out["error"]


def test_missing_gmail_manager():
    out = make().execute("gmail")
    assert out["success"] is False and "GmailAccountManager not available" in out["error"]


def test_missing_credit_card_agent():
    out = make().execute("cc")
    assert out["success"] is False and "CreditCardAgent not initialised" in out["error"]


def test_credit_card_agent_exception():
    def fail():
        raise ValueError("bad statement")
    out = make(credit_card_agent=SimpleNamespace(process_statements=fail)).execute("cc")
    assert out["success"] is False and "bad statement" in out["error"]


def test_processing_history_records_each_command():
    orch = make(gmail_manager=FakeGmail(GMAIL_OK))
    orch.execute("gmail")
    orch.execute("cc")
    assert [h["command"] for h in orch.processing_history] == ["gmail", "cc"]
    assert [h["success"] for h in orch.processing_history] == [True, False]
    assert all(h["status"] == "completed" for h in orch.processing_history)
    assert orch.get_status()["history_count"] == 2


def test_execute_result_shape():
    out = make(gmail_manager=FakeGmail(GMAIL_OK)).execute("gmail")
    assert set(out) == {"success", "result", "error", "timestamp"}
