from __future__ import annotations
"""
tests/test_classify_user_rules.py  (v2)

Fixes vs the first version, based on the real test run against your repo:

1. classify.py catches exceptions per-message internally rather than
   propagating them, so a "raise if called" LLM stub can't be caught with
   pytest.raises() around the node call. Switched to a call-COUNTING stub
   instead -- we assert on how many times .generate() was invoked, not on
   whether it raised.

2. get_user_rule_store() (like your existing get_pattern_cache() /
   get_sender_cache()) is a lazy, once-per-process singleton. It doesn't
   re-read $HOME after the first call, so across multiple tests the first
   one to trigger it "locks in" that test's tmp directory for the rest of
   the run. Fine in production (HOME never changes mid-process), but it
   breaks test isolation. Fixed by explicitly resetting the known
   module-level singletons before each test.
"""

import shutil
import tempfile
from email.header import Header
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


@pytest.fixture(autouse=True)
def isolated_cache_dir(monkeypatch):
    """
    Point ~/.gmail_agent/cache at a fresh throwaway dir for THIS test, and
    reset any already-created singleton caches so they pick it up instead
    of reusing whatever dir an earlier test created them with.
    """
    tmp = tempfile.mkdtemp()
    monkeypatch.setenv("HOME", tmp)
    monkeypatch.delenv("GMAIL_AGENT_DATA_DIR", raising=False)
    monkeypatch.delenv("AGENT_DATA_DIR", raising=False)

    import learning.user_rule_store as urs
    urs._user_rule_store = None

    # Best-effort: your PatternCache / SenderCache singletons live in
    # gmail/cache_pattern.py and gmail/cache_sender.py under these names
    # per the files you shared earlier. Reset them too so a test run
    # doesn't leak pattern/sender state across tests either. If your
    # module names differ, adjust here.
    try:
        import gmail.cache_pattern as cp
        cp._pattern_cache = None
    except Exception:
        pass
    try:
        import gmail.cache_sender as cs
        cs._sender_cache = None
    except Exception:
        pass

    import gmail.classify as classify
    from gmail.cache_pattern import PatternCache
    from gmail.category_config import CategoryConfig
    monkeypatch.setattr(classify, "_structured_cache", PatternCache())
    config = CategoryConfig(config_dir=str(Path(tmp) / "config"))
    prompt_manager = SimpleNamespace(
        compose_prompt=lambda **kw: {"source": "classification", "system": "s", "user": "u"},
        get_default_action=config.get_default_action,
        get_requires_action=config.get_requires_action,
        get_stats=lambda: {"lookup_size": 0, "template_cache_size": 0},
    )
    monkeypatch.setattr(classify, "get_prompt_manager", lambda: prompt_manager)
    monkeypatch.setattr(classify, "get_category_config", lambda: config)
    monkeypatch.setattr(classify, "get_prompt_learner", lambda: SimpleNamespace(
        learn_from_email=lambda **kw: None, get_stats=lambda: {},
    ))

    yield Path(tmp)

    urs._user_rule_store = None
    shutil.rmtree(tmp, ignore_errors=True)


class CountingLLMClient:
    """Records how many times .generate() was called, instead of raising."""

    def __init__(self):
        self.call_count = 0
        self.last_prompt = None

    def generate(self, prompt: str) -> str:
        self.call_count += 1
        self.last_prompt = prompt
        # Minimal, harmless response. If your real classify.py can't parse
        # this it'll log an internal error and skip the item -- that's
        # fine, we only care whether generate() was invoked at all.
        return '{"primary_category": "OTHER", "action": "keep"}'


def build_fake_msg(sender: str, subject: str, body: str, msg_id: str = "test-msg-1"):
    """Use the native Message shape returned by the IMAP client."""
    msg = Message()
    msg["id"], msg["From"], msg["Subject"] = msg_id, sender, subject
    msg.set_payload(body)
    return msg


def test_no_rule_falls_through_to_llm():
    """No user rule, no pattern cache hit -> LLM should be called exactly once."""
    from gmail.classify import create_classify_node

    msg = build_fake_msg(
        sender="noreply@some-unseen-sender.example.com",
        subject="Totally new subject nobody taught",
        body="Some body text.",
    )
    llm = CountingLLMClient()
    node = create_classify_node(llm)
    node({"raw_messages": [msg]})

    assert llm.call_count == 1, (
        f"Expected exactly 1 LLM call for an untaught email, got {llm.call_count}"
    )
    print(f"\n✅ No rule matched -> LLM called {llm.call_count}x, as expected")


@pytest.mark.parametrize(
    "subject,body,category,action",
    [
        (
            "Past Due: Resolve Your Payment Today on your Allstate Policy | Automated Notice | Please Do Not Reply",
            "A registered letter of cancellation has been sent because payment has "
            "not been received. Contact our team immediately to avoid a lapse in coverage.",
            "URGENT_ACTION_REQUIRED", "keep",
        ),
        ("Your insurance premium payment is due",
         "Please pay the outstanding premium on your existing policy.",
         "FINANCE_BILL", "keep"),
        ("Action required: renew your insurance policy",
         "Contact us before expiration to maintain your existing coverage.",
         "URGENT_ACTION_REQUIRED", "keep"),
        ("Save on a new insurance quote",
         "Request a free quote and save on a new policy.",
         "MARKETING", "read"),
        ("Insurance policy contact request",
         "We could not reach you by phone. This is a time sensitive issue. "
         "Contact us as soon as possible regarding your policy.",
         "URGENT_ACTION_REQUIRED", "keep"),
        ("Library renewals notice - do not reply",
         "The following items have been successfully renewed. Note their new due dates.",
         "LIBRARY_ACCOUNT", "keep"),
    ],
)
def test_insurance_llm_result_uses_yaml_action_and_discards_transaction_fields(
    subject, body, category, action,
):
    import json
    from gmail.classify import create_classify_node

    calls = []

    def generate(prompt):
        calls.append(prompt)
        return json.dumps({
            "category": category, "confidence": 1.0, "reason": "Current policy intent",
            "amount": "0.0", "vendor": "", "date": "2023-10-05", "card_last4": "0000",
        })

    result = create_classify_node(SimpleNamespace(generate=generate))({
        "raw_messages": [build_fake_msg("notifications@allstate.ca", subject, body)],
    })
    assert len(calls) == 1
    item, = result["classified"]
    assert item["primary_category"] == category
    assert item["action"] == action
    assert item["amount"] == 0.0
    assert item["vendor"] == item["date"] == ""
    assert item["card_last4"] == "0000"


def test_user_rule_short_circuits_before_llm():
    """A taught rule should classify the email WITHOUT ever calling the LLM."""
    from learning import build_rule
    from gmail.classify import create_classify_node

    sender = "alerts@chasenotify.example.com"
    subject = "Your order #48213 has shipped"
    body = "Your package is on its way."

    build_rule(
        sender=sender, subject=subject, body=body,
        category="SHIPPING_UPDATE", action="READ",
        match_scope="sender_and_subject",
    )

    msg = build_fake_msg(sender=sender, subject="Your order #99871 has shipped", body=body)
    llm = CountingLLMClient()
    node = create_classify_node(llm)
    result = node({"raw_messages": [msg]})

    assert llm.call_count == 0, f"LLM should not have been called, but was called {llm.call_count}x"
    assert result["classified"], "Expected one classified item"
    item = result["classified"][0]
    assert item["primary_category"] == "SHIPPING_UPDATE"
    assert item["action"] == "read"
    assert "user_rule_hit" in item["reason"]
    print(f"\n✅ Short-circuited correctly, 0 LLM calls: {item['reason']}")


def test_stale_purchase_rule_keep_uses_current_generate_policy(monkeypatch):
    import gmail.classify as classify

    monkeypatch.setattr(classify, "check_user_rules", lambda *a, **k: {
        "category": "FINANCE_EXPENSE", "action": "KEEP", "confidence": "exact_sender",
    })
    msg = build_fake_msg("receipts@example.com", "Your purchase",
                         "Purchase at Coffee House. Total: $12.50.")
    result = classify.create_classify_node(CountingLLMClient())({"raw_messages": [msg]})
    item, = result["classified"]
    assert item["primary_category"] == "FINANCE_EXPENSE"
    assert item["action"] == "generate"
    assert item["amount"] == 12.5


def test_clearing_rules_restores_llm_path():
    """After clear(), a previously-taught sender/subject should hit the LLM again."""
    from learning import build_rule, get_user_rule_store
    from gmail.classify import create_classify_node

    sender = "alerts@chasenotify.example.com"
    subject = "Your order #48213 has shipped"
    body = "Your package is on its way."

    build_rule(sender=sender, subject=subject, body=body,
               category="SHIPPING_UPDATE", action="READ",
               match_scope="sender_and_subject")

    get_user_rule_store().clear()

    msg = build_fake_msg(sender=sender, subject="Your order #99871 has shipped", body=body)
    llm = CountingLLMClient()
    node = create_classify_node(llm)
    node({"raw_messages": [msg]})

    assert llm.call_count == 1, f"Expected the LLM path to resume after clear(), got {llm.call_count} calls"
    print(f"\n✅ After clear(), LLM called {llm.call_count}x again, as expected")


@pytest.mark.parametrize("encoded_subject", [False, True])
def test_coop_correction_survives_repeated_check_email(isolated_cache_dir, encoded_subject, monkeypatch):
    import asyncio
    from gmail.account_manager import GmailAccountManager
    from gmail.review_queue import ReviewQueue
    from learning.user_rule_store import invalidate_user_rule_store
    from telegram_agent import TelegramAgent
    from utils.license import License

    monkeypatch.setattr("gmail.account_manager.get_license", lambda: License(True, "pro", ""))

    sender = "Calgary Co-op <no-reply@links.mycalgarycoop.com>"
    subject = "Earn 3% on your prescriptions"
    body = ("Did you know with your Calgary Co-op Membership you earn 3% patronage on the full "
            "cost of prescriptions, even the portion covered by your insurance plan? "
            "*Some restrictions apply. Visit calgarycoop.com/patronage for more details.")
    msg = build_fake_msg(sender, subject, body, "TEST_coop")
    from email.utils import formatdate
    msg["Date"] = formatdate(localtime=True)
    if encoded_subject:
        msg.replace_header("Subject", Header(subject, "utf-8").encode())
    ReviewQueue.enqueue(
        {"id": msg["id"], "msg": msg, "sender": sender, "subject": subject,
         "primary_category": "HEALTHCARE", "confidence": 0.5},
        account_email="me@example.test", reason="wrong category", body=body,
    )
    correction = ReviewQueue.resolve_with_result(msg["id"], corrected_category="MARKETING")
    assert correction["ok"] and correction["rule_created"], correction
    from learning.memory_store import MemoryStore
    assert any(
        example["y"] == "MARKETING"
        for example in MemoryStore(account_id="profile").read("examples").values()
    )

    marked_read = []
    manager = GmailAccountManager.__new__(GmailAccountManager)
    manager.clients = {"me@example.test": SimpleNamespace(
        email="me@example.test",
        ensure_connected=lambda: True,
        fetch_all_unread=lambda: [msg],
        mark_as_read=lambda mid: marked_read.append(mid),
    )}
    manager.settings = SimpleNamespace(receipts_dir=isolated_cache_dir / "receipts")
    manager.expenses_agent = None
    manager.llm_client = CountingLLMClient()

    bot = TelegramAgent.__new__(TelegramAgent)
    bot.settings = SimpleNamespace(telegram_user_id="")
    bot.gmail_manager = manager
    bot._sweep_running = False
    bot._background_tasks = set()
    bot._safe_send_message = AsyncMock()
    bot._send_audio_summary = AsyncMock()

    async def check_twice():
        for _ in range(2):
            invalidate_user_rule_store()
            await bot.check_email_command(
                SimpleNamespace(message=SimpleNamespace(text="/check_email")),
                SimpleNamespace(args=[]),
            )
            await asyncio.gather(*list(bot._background_tasks))
            entry = ReviewQueue.get(msg["id"])
            assert entry["primary_category"] == "MARKETING", entry
            assert entry["action"] == "READ" and entry["status"] == "logged", entry
            assert "user_rule_hit" in entry["reason"], entry
            assert not bot._sweep_running

    asyncio.run(check_twice())
    assert manager.llm_client.call_count == 0
    assert marked_read == ["TEST_coop", "TEST_coop"]
    assert any("marketing" in call.args[1] and "READ" in call.args[1]
               for call in bot._safe_send_message.call_args_list)


def test_legacy_marketing_keep_rule_is_read():
    from learning import build_rule
    from gmail.classify import create_classify_node
    sender = "Calgary Co-op <no-reply@links.mycalgarycoop.com>"
    subject = "Earn 3% on your prescriptions"
    build_rule(sender, subject, "Membership patronage.", "MARKETING", "KEEP")
    llm = CountingLLMClient()
    result = create_classify_node(llm)({"raw_messages": [
        build_fake_msg(sender, subject, "Membership patronage.")
    ]})
    assert llm.call_count == 0
    item = result["classified"][0]
    assert item["action"] == "read" and not item["needs_review"]