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
from pathlib import Path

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
    """
    Mirrors the shape gmail_api.py's fetch_unread() produces. Adjust if
    your real get_header()/get_email_body() read different fields.
    """
    return {
        "id": msg_id,
        "payload": {
            "headers": [
                {"name": "From", "value": sender},
                {"name": "Subject", "value": subject},
            ]
        },
        "snippet": body[:100],
        "raw": body.encode("utf-8"),
        "body": body,
    }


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
