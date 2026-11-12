import asyncio
from types import SimpleNamespace

import pytest

pytest.importorskip("telegram")

from telegram_agent import TelegramAgent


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
    assert "set_commands" in agent.application.events
