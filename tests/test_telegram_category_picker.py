from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace

import pytest

pytest.importorskip("telegram")

import telegram_agent as ta  # noqa: E402
from telegram_agent import TelegramAgent  # noqa: E402

FAKE_CATS = [
    "FINANCE_EXPENSE", "FINANCE_BILL", "FINANCE_ALERT", "FINANCE_INCOME",
    "FINANCE_INVESTMENT", "FINANCE_STATEMENT", "FINANCE_TAX", "TRAVEL_FLIGHT", "TRAVEL_HOTEL",
    "MARKETING", "JOB_SEARCH", "OTHER", "ACCOUNT_SECURITY", "WORK_PROJECT", "WORK_MEETING",
]
LONG_ID = "19a" + "f" * 40


def make_agent(monkeypatch, cats=FAKE_CATS):
    agent = TelegramAgent.__new__(TelegramAgent)
    agent.settings = SimpleNamespace(telegram_user_id="")
    if cats is None:
        def getter(*a, **k):
            raise RuntimeError("loader down")
    else:
        def getter(*a, **k):
            return SimpleNamespace(get_categories=lambda: {c: {} for c in cats})
    # Replace the module in sys.modules so other tests' stubs of the `gmail` package can't interfere.
    monkeypatch.setitem(sys.modules, "gmail.category_config", SimpleNamespace(get_category_config=getter))
    return agent


def datas(markup):
    return [b.callback_data for row in markup.inline_keyboard for b in row]


class FakeQuery:
    def __init__(self, data):
        self.data = data
        self.from_user = SimpleNamespace(id=1)
        self.message = SimpleNamespace(text="card", reply_markup=None)
        self.answers = []
        self.markup = None
        self.text = None

    async def answer(self, text=None, show_alert=False):
        self.answers.append(text)

    async def edit_message_reply_markup(self, reply_markup=None):
        self.markup = reply_markup

    async def edit_message_text(self, text, parse_mode=None, reply_markup=None):
        self.text = text
        self.markup = reply_markup


def run(agent, data, monkeypatch, resolved=None, current="OTHER"):
    q = FakeQuery(data)
    calls = []

    def fake_resolve(message_id, corrected_category=None, resolved_by=None):
        calls.append((message_id, corrected_category))
        return {"ok": True, "rule_created": False, "reason": "x"}

    monkeypatch.setattr(ta.ReviewQueue, "resolve_with_result", staticmethod(fake_resolve))
    monkeypatch.setattr(ta.ReviewQueue, "get", staticmethod(lambda mid: {"primary_category": current}))
    asyncio.run(agent.handle_review_callback(SimpleNamespace(callback_query=q), None))
    return q, calls


def test_all_categories_reachable_and_callbacks_within_limit(monkeypatch):
    agent = make_agent(monkeypatch)
    top = agent._category_choice_keyboard(LONG_ID)
    reachable = set()
    all_data = datas(top)
    names = agent._category_names()
    for d in datas(top):
        if d.startswith("rv|back"):
            continue
        _, kind, _, idx = d.split("|")
        if kind == "cat":
            reachable.add(names[int(idx)])
        elif kind == "grp":
            sub = agent._category_choice_keyboard(LONG_ID, group=int(idx))
            all_data += datas(sub)
            reachable.update(names[int(x.split("|")[3])] for x in datas(sub) if x.split("|")[1] == "cat")
    assert reachable == set(FAKE_CATS)
    assert all(len(d.encode()) <= 64 for d in all_data)


def test_saved_protected_correction_explains_keep_action(monkeypatch):
    agent = make_agent(monkeypatch)
    monkeypatch.setattr(ta.ReviewQueue, "resolve_with_result", staticmethod(lambda *a, **kw: {
        "ok": True, "rule_created": True, "summary": "MARKETING (KEEP)",
        "reason": "sensitive subject - correction learned, email kept unread",
    }))
    query = FakeQuery("rv|cat|1|MARKETING")
    asyncio.run(agent.handle_review_callback(SimpleNamespace(callback_query=query), None))
    assert "Rule saved" in query.text and "KEEP" in query.text
    assert "correction learned, email kept unread" in query.text
    assert "rv|wrong|1" in datas(query.markup)


def test_singletons_shown_directly_and_groups_collapsed(monkeypatch):
    agent = make_agent(monkeypatch)
    labels = [b.text for row in agent._category_choice_keyboard("1").inline_keyboard for b in row]
    assert any("FINANCE" in t and "(7)" in t for t in labels)
    assert "MARKETING" in labels and "OTHER" in labels
    assert "FINANCE_TAX" not in labels


def test_group_category_back_round_trip(monkeypatch):
    agent = make_agent(monkeypatch)
    q, _ = run(agent, "rv|wrong|m1", monkeypatch)
    grp = next(d for d in datas(q.markup) if "|grp|" in d)
    q2, _ = run(agent, grp, monkeypatch)
    sub = datas(q2.markup)
    assert sub[-1] == "rv|wrong|m1"
    cat = sub[0]
    q3, calls = run(agent, cat, monkeypatch)
    assert calls and calls[0][0] == "m1" and calls[0][1] in FAKE_CATS
    q4, _ = run(agent, "rv|back|m1", monkeypatch)
    assert "rv|confirm|m1" in datas(q4.markup)


def test_current_category_listed_first(monkeypatch):
    agent = make_agent(monkeypatch)
    sub = agent._category_choice_keyboard("m", current="FINANCE_TAX", group=0)
    first = sub.inline_keyboard[0][0]
    assert first.text.startswith("●") and "FINANCE_TAX" in first.text


@pytest.mark.parametrize("data", ["rv|grp|m1|99", "rv|grp|m1|x", "rv|cat|m1|999", "rv|cat|m1|"])
def test_invalid_index_handled(monkeypatch, data):
    agent = make_agent(monkeypatch)
    q, calls = run(agent, data, monkeypatch)
    assert not calls and q.text is None
    assert any(a for a in q.answers if a)


def test_legacy_name_callback_still_works(monkeypatch):
    agent = make_agent(monkeypatch)
    _, calls = run(agent, "rv|cat|m1|FINANCE_STATEMENT", monkeypatch)
    assert calls == [("m1", "FINANCE_STATEMENT")]


def test_loader_failure_never_offers_a_stale_python_catalog(monkeypatch):
    agent = make_agent(monkeypatch, cats=None)
    with pytest.raises(RuntimeError, match="loader down"):
        agent._category_choice_keyboard("m1")


def test_empty_policy_never_offers_a_stale_python_catalog(monkeypatch):
    agent = make_agent(monkeypatch, cats=[])
    with pytest.raises(ValueError, match="no categories"):
        agent._category_choice_keyboard("m1")


@pytest.mark.parametrize("action", ["wrong", "grp", "cat"])
def test_policy_failure_is_reported_to_user_without_saving(monkeypatch, action):
    agent = make_agent(monkeypatch, cats=None)
    query, calls = run(agent, f"rv|{action}|m1|0", monkeypatch)
    assert not calls
    assert query.markup is None
    assert any("policy could not be loaded" in answer for answer in query.answers if answer)


def test_no_dashboard_links(monkeypatch):
    agent = make_agent(monkeypatch)
    agent.settings.ui_base_url = "http://x"
    for kb in (agent._review_item_keyboard("m", "FINANCE_TAX"), agent._category_choice_keyboard("m")):
        assert all(b.url is None for row in kb.inline_keyboard for b in row)
