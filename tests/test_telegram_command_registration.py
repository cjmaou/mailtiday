import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from time import time

import pytest

pytest.importorskip("telegram")

from telegram_agent import TelegramAgent
from utils.license import License
import telegram_agent as ta


class FakeBot:
    def __init__(self, events):
        self.events = events
        self.commands = []

    async def set_my_commands(self, commands):
        self.commands = commands
        self.events.append("set_commands")


class FakeUpdater:
    def __init__(self, events):
        self.events = events

    async def start_polling(self, **kwargs):
        self.events.append("start_polling")
        raise asyncio.CancelledError

    async def stop(self):
        pass


class FakeApplication:
    def __init__(self):
        self.events = []
        self.bot = FakeBot(self.events)
        self.updater = FakeUpdater(self.events)

    async def initialize(self):
        self.events.append("initialize")

    async def start(self):
        self.events.append("start")

    async def stop(self):
        pass

    async def shutdown(self):
        pass


def test_clear_chat_command_is_registered_during_manual_startup():
    agent = TelegramAgent.__new__(TelegramAgent)
    agent.application = FakeApplication()

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(agent.start())

    commands = {command.command for command in agent.application.bot.commands}
    assert "clear_chat" in commands
    assert "reprocess_24h" in commands
    assert "check_email" not in commands
    assert "today" in commands
    assert agent.application.events.index("set_commands") < agent.application.events.index("start_polling")


def test_clear_chat_refreshes_slash_command_menu(monkeypatch):
    agent = TelegramAgent.__new__(TelegramAgent)
    agent.settings = SimpleNamespace(telegram_user_id="")
    agent.application = FakeApplication()
    agent._message_ids = set()

    async def fake_send_message(update, text):
        pass

    monkeypatch.setattr(agent, "_safe_send_message", fake_send_message)
    update = SimpleNamespace(message=SimpleNamespace(chat_id=1))
    asyncio.run(agent.clear_chat_command(update, None))

    commands = {command.command for command in agent.application.bot.commands}
    assert "clear_chat" in commands
    assert "reprocess_24h" in commands
    assert "set_commands" in agent.application.events


def test_reprocess_24h_telegram_command_bypasses_tracker_and_reports_scope():
    agent = TelegramAgent.__new__(TelegramAgent)
    agent.settings = SimpleNamespace(telegram_user_id="")
    agent.application = FakeApplication()
    agent.gmail_manager = SimpleNamespace(process_all=Mock(return_value={
        "status": "success", "processed_emails": [],
    }))
    agent.master_agent = None
    agent._sweep_running = False
    agent._background_tasks = set()
    agent._safe_send_message = AsyncMock(return_value=True)
    agent._send_audio_summary = AsyncMock()
    update = SimpleNamespace(message=SimpleNamespace(text="/reprocess_24h"))

    async def run():
        await agent.check_email_command(update, SimpleNamespace(args=[]))
        await asyncio.gather(*list(agent._background_tasks))

    asyncio.run(run())

    args, kwargs = agent.gmail_manager.process_all.call_args
    assert args == (None,)
    assert 0 < time() - kwargs["reprocess_since"] < 24 * 60 * 60 + 5
    assert any("read and unread" in call.args[1] for call in agent._safe_send_message.await_args_list)
    assert not agent._sweep_running
@pytest.mark.parametrize("command", ["monthly_expenses_command", "yearly_expenses_command"])
@pytest.mark.parametrize("user_id,configured_id,chat_type,chat_id", [
    (2, "1", "private", 2),
    (1, "", "private", 1),
    (1, "1", "group", -100),
    (1, "1", "private", 2),
    (None, "1", "private", 1),
])
def test_reports_reject_unauthorized_requests_before_reading_data(
        monkeypatch, command, user_id, configured_id, chat_type, chat_id):
    agent = TelegramAgent.__new__(TelegramAgent)
    agent.settings = SimpleNamespace(telegram_user_id=configured_id, receipts_dir="receipts")
    agent._safe_send_message = AsyncMock()
    build = Mock()
    license_check = Mock()
    monkeypatch.setattr(ta, "build_summary", build)
    monkeypatch.setattr(ta, "get_license", license_check)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=user_id) if user_id is not None else None,
        effective_chat=SimpleNamespace(type=chat_type, id=chat_id),
    )
    asyncio.run(getattr(agent, command)(update, None))
    build.assert_not_called()
    license_check.assert_not_called()


@pytest.mark.parametrize("command,text", [
    ("monthly_expenses_command", "check monthly expenses"),
    ("yearly_expenses_command", "check yearly expense"),
])
@pytest.mark.parametrize("natural", [False, True])
@pytest.mark.parametrize("allowed", [False, True])
def test_report_entitlement_applies_to_slash_and_natural_commands(
        monkeypatch, command, text, natural, allowed):
    agent = TelegramAgent.__new__(TelegramAgent)
    agent.settings = SimpleNamespace(telegram_user_id="1", receipts_dir="receipts")
    agent._safe_send_message = AsyncMock()
    license_ = License(allowed, "pro" if allowed else "trial", "",
                       features=frozenset({"reports"}) if allowed else frozenset())
    monkeypatch.setattr(ta, "get_license", lambda: license_)
    build = Mock(return_value={"receipt_count": 1, "by_month_category": {}})
    monkeypatch.setattr(ta, "build_summary", build)
    monkeypatch.setattr(ta, "format_for_telegram", lambda summary, months: "Monthly report")
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=1),
        effective_chat=SimpleNamespace(type="private", id=1),
        message=SimpleNamespace(text=text),
    )
    handler = agent.handle_natural_text_commands if natural else getattr(agent, command)
    asyncio.run(handler(update, None))
    if allowed:
        build.assert_called_once_with("receipts")
        assert "not available" not in agent._safe_send_message.await_args.args[1]
    else:
        build.assert_not_called()
        assert "not available" in agent._safe_send_message.await_args.args[1]
