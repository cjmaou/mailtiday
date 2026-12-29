from __future__ import annotations
"""Regression tests for the never-auto-READ policy (gmail/safety.py and its call sites).

The three senders from the original bug report are used throughout:
  Government of Alberta <noreply@health.alberta.ca>
  TransUnion <transunion@em-tuci.transunion.com>
  MyChart <DoNotReplyConnectCareMyChart@ahs.ca>
"""
import json
import logging
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

import pytest

logging.disable(logging.CRITICAL)

GOV = "Government of Alberta <noreply@health.alberta.ca>"
TU = "TransUnion <transunion@em-tuci.transunion.com>"
MYCHART = "MyChart <DoNotReplyConnectCareMyChart@ahs.ca>"
PROTECTED_SENDERS = [GOV, TU, MYCHART]
ORDINARY = "Amazon <deals@amazon.com>"


def make_msg(frm, subject="Hello", body="body text"):
    m = Message()
    m["From"], m["Subject"], m["id"] = frm, subject, "101"
    m.set_payload(body)
    return m


class FakeClient:
    """Records every attempt to set \\Seen."""
    def __init__(self):
        self.read = []
        self.modified = []

    def mark_as_read(self, msg_id, **kw):
        self.read.append(msg_id)
        return True

    def modify_message(self, msg_id, remove_labels=None, **kw):
        self.modified.append((msg_id, remove_labels))


class FakeAgent:
    def __init__(self):
        self.service = FakeClient()


def read_item(frm, subject="Hello", category="NEWS_DIGESTS", confidence=0.95, action="read"):
    return {"id": "101", "msg": make_msg(frm, subject), "sender": frm, "subject": subject,
            "primary_category": category, "category": category.lower(),
            "action": action, "confidence": confidence, "reason": "llm: test"}


# ─── safety.py: sender / subject / category rules ───────────────────────────

@pytest.mark.parametrize("sender", PROTECTED_SENDERS + [
    "TransUnion,<transunion@em-tuci.transunion.com>",          # exact form from the report
    "Equifax Canada <alerts@mail.equifax.ca>",
    "Experian <no-reply@experian.com>",
    "Service Canada <noreply@servicecanada.gc.ca>",
    "CRA <donotreply@cra-arc.gc.ca>",
    "=?UTF-8?B?VHJhbnNVbmlvbg==?= <x@mail.example.com>",         # encoded display name 'TransUnion'
    "City of Calgary <noreply@news.example.org>",                 # display-name only
    "transunion.com", "@ahs.ca",                                  # rule-pattern style input
    "Patient Portal <PatientPortal@someclinic.example>",
])
def test_protected_senders(sender):
    from gmail.safety import is_protected_sender
    assert is_protected_sender(sender), sender


@pytest.mark.parametrize("sender", [
    ORDINARY, "Best Buy <promo@em.bestbuy.com>", "Nike <news@nike.com>",
    "Substack <hello@substack.com>", "",
])
def test_ordinary_senders_not_protected_by_sender_rules(sender):
    from gmail.safety import is_protected_sender
    assert not is_protected_sender(sender), sender


@pytest.mark.parametrize("subject", [
    "Your test results are ready", "New appointment scheduled", "Your credit report has changed",
    "Fraud alert on your file", "Notice of Assessment", "Prescription ready for pickup",
])
def test_sensitive_subjects(subject):
    from gmail.safety import subject_protection_reason
    assert subject_protection_reason(subject)


@pytest.mark.parametrize("subject", ["50% off this weekend", "Weekly digest", "Your order has shipped"])
def test_ordinary_subjects(subject):
    from gmail.safety import subject_protection_reason
    assert subject_protection_reason(subject) is None


@pytest.mark.parametrize("cat", ["HEALTHCARE", "GOVERNMENT_HEALTH", "GOVERNMENT_LEGAL",
                                 "IDENTITY_CREDIT", "FINANCE_TAX", "account_security"])
def test_protected_categories(cat):
    from gmail.safety import is_protected
    assert is_protected(cat, "")


def test_extra_domains_and_keywords_from_env(monkeypatch):
    from gmail.safety import is_protected_sender, subject_protection_reason
    assert not is_protected_sender("x <a@myhospital.example>")
    monkeypatch.setenv("GMAIL_AGENT_PROTECTED_DOMAINS", "myhospital.example")
    monkeypatch.setenv("GMAIL_AGENT_PROTECTED_KEYWORDS", "dr smith")
    assert is_protected_sender("x <a@mail.myhospital.example>")
    assert subject_protection_reason("Message from Dr Smith")


# ─── confidence handling ────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,expected", [(0.9, 0.9), ("0.9", 0.9), (90, 0.9), ("90%", 0.9),
                                          ("high", None), (None, None), (True, None)])
def test_coerce_confidence(raw, expected):
    from gmail.safety import coerce_confidence
    assert coerce_confidence(raw) == expected


def test_evaluate_read_matrix(monkeypatch):
    from gmail.safety import evaluate_read
    assert evaluate_read(read_item(ORDINARY, confidence=0.95)).allowed
    low = evaluate_read(read_item(ORDINARY, confidence=0.5))
    assert not low.allowed and low.code == "low_confidence"
    missing = read_item(ORDINARY); missing.pop("confidence")
    assert not evaluate_read(missing).allowed                       # fails closed
    for s in PROTECTED_SENDERS:                                     # protected beats 100% confidence
        d = evaluate_read(read_item(s, confidence=1.0))
        assert not d.allowed and d.code == "protected"
    monkeypatch.setenv("GMAIL_READ_MIN_CONFIDENCE", "0")            # gate off, protection stays
    assert evaluate_read(read_item(ORDINARY, confidence=0.1)).allowed
    assert not evaluate_read(read_item(TU, confidence=1.0)).allowed


def test_enforce_read_policy_flags_for_review():
    from gmail.safety import enforce_read_policy
    item = read_item(TU)
    assert enforce_read_policy(item) is True
    assert item["action"] == "keep" and item["requires_action"] and item["needs_review"]
    assert "safety_override" in item["reason"]
    ok = read_item(ORDINARY)
    assert enforce_read_policy(ok) is False and ok["action"] == "read"
    keep = read_item(TU, action="keep")
    assert enforce_read_policy(keep) is False                       # only touches action=read


# ─── helpers.mark_email_read: the choke point ───────────────────────────────

def test_choke_point_blocks_protected_even_with_msg_only():
    from gmail.helpers import mark_email_read
    for s in PROTECTED_SENDERS:
        client = FakeClient()
        assert mark_email_read(client, "1", msg=make_msg(s)) is False
        assert client.read == []


def test_choke_point_allows_ordinary():
    from gmail.helpers import mark_email_read
    client = FakeClient()
    assert mark_email_read(client, "1", msg=make_msg(ORDINARY, "Big sale")) is True
    assert client.read == ["1"]


def test_choke_point_checks_category_via_item():
    from gmail.helpers import mark_email_read
    client = FakeClient()
    item = read_item(ORDINARY, category="HEALTHCARE")
    assert mark_email_read(client, "1", msg=item["msg"], item=item) is False


def test_choke_point_fails_closed_without_context(monkeypatch):
    from gmail.helpers import mark_email_read
    client = FakeClient()
    assert mark_email_read(client, "1") is False and client.read == []
    monkeypatch.setenv("GMAIL_AGENT_ALLOW_UNVERIFIED_READ", "true")
    assert mark_email_read(client, "1") is True


def test_choke_point_fails_closed_when_check_crashes(monkeypatch):
    import gmail.safety as safety
    from gmail.helpers import mark_email_read
    monkeypatch.setattr(safety, "item_protection_reason", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("boom")))
    client = FakeClient()
    assert mark_email_read(client, "1", msg=make_msg(ORDINARY)) is False
    assert client.read == []


# ─── graph nodes ────────────────────────────────────────────────────────────

def test_unimportant_node_never_reads_protected():
    from gmail.unimportant import create_unimportant_node
    agent = FakeAgent()
    items = [read_item(s, category=c, confidence=0.99)
             for s, c in zip(PROTECTED_SENDERS, ["NEWS_DIGESTS", "NEWS_DIGESTS", "WORK_NOTIFICATION"])]
    result = create_unimportant_node(agent)({"classified": items})
    assert agent.service.read == [] and result["marked_read_count"] == 0
    assert all(i["action"] == "keep" and i["needs_review"] for i in items)


def test_unimportant_node_still_reads_confident_ordinary_marketing():
    from gmail.unimportant import create_unimportant_node
    agent = FakeAgent()
    result = create_unimportant_node(agent)({"classified": [read_item(ORDINARY, "Big sale", confidence=0.95)]})
    assert agent.service.read == ["101"] and result["marked_read_count"] == 1


def test_unimportant_node_keeps_low_confidence_non_marketing():
    from gmail.unimportant import create_unimportant_node
    agent = FakeAgent()
    item = read_item(ORDINARY, "Big sale", confidence=0.55)
    create_unimportant_node(agent)({"classified": [item]})
    assert agent.service.read == [] and item["action"] == "keep"


def test_download_node_passes_context_and_blocks_protected(monkeypatch, tmp_path):
    import gmail.download as download
    monkeypatch.setattr(download, "download_attachments", lambda *_a, **_k: [])
    agent = FakeAgent()
    node = download.create_download_node(agent, SimpleNamespace(receipts_dir=str(tmp_path)))
    prot = read_item(TU, action="download"); prot["has_attachment"] = True
    ordn = read_item(ORDINARY, "Your receipt", action="download"); ordn["has_attachment"] = True
    node({"classified": [prot]})
    assert agent.service.read == []
    node({"classified": [ordn]})
    assert agent.service.read == ["101"]


def test_generate_node_never_marks_keep_items_read():
    import gmail.generate as gen
    for s in PROTECTED_SENDERS + [ORDINARY]:
        agent = FakeAgent()
        item = read_item(s, action="keep", category="OTHER")
        item["amount"] = 0
        gen.TransactionProcessor(agent, None, None).process_item(item)
        assert agent.service.read == [], s


def test_generate_guard_holds_if_email_id_is_ever_populated_early(monkeypatch):
    """Today context.email_id is only set inside _process_purchase, which makes the
    process_item fall-through to mark_email_read dead code for non-purchases. A
    refactor that sets it early would make it live - the action guard must hold."""
    import gmail.generate as gen

    class EagerContext(gen.TransactionContext):
        def __init__(self, item, *a, **k):
            super().__init__(item, *a, **k)
            self.email_id = str(item.get("id", ""))

    monkeypatch.setattr(gen, "TransactionContext", EagerContext)
    agent = FakeAgent()
    gen.TransactionProcessor(agent, None, None).process_item(read_item(ORDINARY, "Big sale", action="keep", category="OTHER"))
    assert agent.service.read == []                                   # explicit KEEP respected
    gen.TransactionProcessor(agent, None, None).process_item(read_item(ORDINARY, "Big sale", action="read", category="MARKETING"))
    assert agent.service.read == ["101"]                              # genuine read still works


# ─── classify node end-to-end (real node, fake LLM that is confidently wrong) ─

class _FakePM:
    def __init__(self):
        from gmail.category_config import CategoryConfig
        self._cfg = CategoryConfig(config_dir="/nonexistent")
    def compose_prompt(self, **kw): return {"source": "classification", "system": "s", "user": "u"}
    def get_default_action(self, c): return self._cfg.get_default_action(c)
    def get_requires_action(self, c): return self._cfg.get_requires_action(c)
    def get_stats(self): return {"lookup_size": 0, "template_cache_size": 0}


class _FakeLearner:
    def __init__(self): self.seen = []
    def learn_from_email(self, **kw): self.seen.append((kw["sender"], kw["category"], kw["action"]))
    def get_stats(self): return {}


class _FakeCache:
    def get(self, *a, **k): return None, None
    def get_stats(self): return {"total_patterns": 0}
    def learn_pattern(self, **k): pass


class _FakeLLM:
    def __init__(self, category, confidence): self.payload = {"category": category, "confidence": confidence, "reason": "promo"}
    def generate(self, prompt): return json.dumps(self.payload)


@pytest.fixture
def classify_env(monkeypatch):
    import gmail.classify as classify
    learner = _FakeLearner()
    monkeypatch.setattr(classify, "get_prompt_manager", lambda *a, **k: _FakePM())
    monkeypatch.setattr(classify, "get_prompt_learner", lambda *a, **k: learner)
    monkeypatch.setattr(classify, "check_user_rules", lambda *a, **k: None)
    monkeypatch.setattr(classify, "_structured_cache", _FakeCache())
    return classify, learner


@pytest.mark.parametrize("sender", PROTECTED_SENDERS)
def test_classify_keeps_protected_even_when_llm_says_marketing_with_high_confidence(classify_env, sender):
    classify, learner = classify_env
    out = classify.create_classify_node(_FakeLLM("MARKETING", 0.99))({"raw_messages": [make_msg(sender, "Hi")]})
    item = out["classified"][0]
    if sender == GOV:
        assert item["primary_category"] == "GOVERNMENT" and item["action"] == "keep"
    else:
        assert item["action"] == "read" and not item["needs_review"]
        assert learner.seen and all(a == "READ" for _s, _c, a in learner.seen)


def test_classify_marketing_user_rule_reads_protected_sender(classify_env, monkeypatch):
    classify, _ = classify_env
    monkeypatch.setattr(classify, "check_user_rules",
                        lambda *a, **k: {"category": "MARKETING", "action": "READ", "confidence": "exact_sender"})
    out = classify.create_classify_node(_FakeLLM("MARKETING", 0.99))({"raw_messages": [make_msg(TU)]})
    assert out["classified"][0]["action"] == "read"


def test_classify_low_confidence_marketing_is_read(classify_env):
    classify, _ = classify_env
    out = classify.create_classify_node(_FakeLLM("MARKETING", 0.5))({"raw_messages": [make_msg(ORDINARY, "Big sale")]})
    assert out["classified"][0]["action"] == "read" and not out["classified"][0]["needs_review"]


def test_classify_string_confidence_no_longer_crashes_item(classify_env):
    classify, _ = classify_env
    out = classify.create_classify_node(_FakeLLM("MARKETING", "0.95"))({"raw_messages": [make_msg(ORDINARY, "Big sale")]})
    item = out["classified"][0]
    assert not out["errors"] and item["action"] == "read" and item["confidence"] == 0.95


def test_classify_confident_ordinary_marketing_still_read(classify_env):
    classify, _ = classify_env
    out = classify.create_classify_node(_FakeLLM("MARKETING", 0.95))({"raw_messages": [make_msg(ORDINARY, "Big sale")]})
    assert out["classified"][0]["action"] == "read"


# ─── gmail_agent / gmail_api (the two other \Seen paths) ────────────────────

def _agent(tmp_path, client):
    import gmail.gmail_agent as ga
    settings = SimpleNamespace(receipts_dir=str(tmp_path / "r"), gmail_sender_cache=str(tmp_path / "c.json"))
    return ga.GmailAPI(settings, client)


def test_gmail_agent_apply_classification_respects_policy(tmp_path):
    client = FakeClient()
    agent = _agent(tmp_path, client)
    items = [read_item(s, confidence=0.99) for s in PROTECTED_SENDERS]
    agent.apply_classification(items)
    assert client.modified == []
    # sender cache must not have learned them as unimportant
    for s in PROTECTED_SENDERS:
        assert agent._sender_cache.get(s) in (True, None)

    agent.apply_classification([read_item(ORDINARY, "Big sale", category="MARKETING", confidence=0.95)])
    assert client.modified == [("101", ["UNREAD"])]


def test_gmail_agent_explicit_keep_and_other_category_are_not_read(tmp_path):
    import gmail.gmail_agent as ga
    assert "other" not in ga.NON_IMPORTANT_CATEGORIES
    client = FakeClient()
    agent = _agent(tmp_path, client)
    agent.apply_classification([read_item(ORDINARY, category="OTHER", action="keep")])
    assert client.modified == []


def test_gmail_agent_extract_sender_understands_message_objects(tmp_path):
    agent = _agent(tmp_path, FakeClient())
    assert "ahs.ca" in agent._extract_sender(make_msg(MYCHART))
    gmail_dict = {"payload": {"headers": [{"name": "From", "value": TU}]}}
    assert "transunion" in agent._extract_sender(gmail_dict)
    assert agent._extract_sender({}) == "unknown"


def test_gmail_agent_process_emails_shim_never_reads_unknown_or_protected(tmp_path):
    client = FakeClient()
    agent = _agent(tmp_path, client)
    # Poison the cache: pretend these were once learned as "not important".
    agent._sender_cache.learn("unknown", False, "marketing")
    agent._sender_cache.learn(TU, False, "marketing")
    agent.fetch_unread = lambda max_results=50: [
        {"id": "1", "payload": {"headers": [{"name": "From", "value": TU}]}},
        {"id": "2", "payload": {"headers": []}},
        {"id": "3", "payload": {"headers": [{"name": "From", "value": ORDINARY}]}},
    ]
    agent.process_emails()
    assert [m for m, _ in client.modified] == []  # 3 has no cache entry -> conservative keep


def test_gmail_api_apply_classification_respects_policy():
    from gmail.gmail_api import GmailAPI
    client = FakeClient()
    api = GmailAPI(client)
    out = api.apply_classification([read_item(s, confidence=0.99) for s in PROTECTED_SENDERS])
    assert client.read == [] and out["marked_read"] == 0
    # item ids are ints on the IMAP path
    ordinary = read_item(ORDINARY, "Big sale", confidence=0.95); ordinary["id"] = "55"
    out = api.apply_classification([ordinary])
    assert client.read == [55] and out["marked_read"] == 1


# ─── category config / review queue ─────────────────────────────────────────

def test_category_defaults_cover_protected_categories():
    from gmail.category_config import CategoryConfig
    cfg = CategoryConfig(config_dir="/nonexistent")
    for cat in ("PERSONAL", "GOVERNMENT", "FINANCE_ALERT", "ACCOUNT_SECURITY",
                "URGENT_ACTION_REQUIRED", "NEEDS_REVIEW"):
        assert cfg.get_default_action(cat) == "KEEP", cat
        assert cat in cfg.get_force_keep_categories(), cat
        assert cat in cfg.get_never_read_categories(), cat
    for legacy in ("HEALTHCARE", "PERSONAL_ADMIN", "FINANCE_TAX", "FINANCE_BILL"):
        assert cfg.get_default_action(legacy) == "KEEP", legacy
    assert cfg.get_default_action("TOTALLY_UNKNOWN") == "KEEP"       # unknown stays fail-safe


def test_review_queue_learns_protected_category_with_keep_action(monkeypatch):
    import sys, types
    import gmail.review_queue as rq
    built = []
    fake = types.ModuleType("learning.rule_builder"); fake.build_rule = lambda **k: built.append(k) or "rid"
    monkeypatch.setitem(sys.modules, "learning.rule_builder", fake)
    monkeypatch.setattr(rq, "_category_default_action", lambda c: "READ")
    result = rq.apply_correction_to_rule_store(TU, "Offer", "body", "NEWS_DIGESTS")
    assert result["ok"] and result["reason"]
    assert len(built) == 1 and built[0]["category"] == "NEWS_DIGESTS"
    assert built[0]["action"] == "KEEP"
    rq.apply_correction_to_rule_store(ORDINARY, "Offer", "body", "MARKETING")
    assert len(built) == 2 and built[1]["action"] == "READ"