"""
Tests for rule BUILDING (a Telegram correction becomes a rule) and rule APPLYING
(a later email is matched against the learned rules).

Run from the project root, inside the project's virtualenv:
    python3 tests/test_user_rules.py          # plain runner, prints PASS/FAIL/SKIP
    python3 -m pytest tests/test_user_rules.py -v   # also works with pytest

Every test runs against a throw-away HOME directory - your real ~/.gmail_agent is never touched.
"""
import functools
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sample_emails import SAMPLES as S, apply_to, correct, enqueue_sample  # noqa: E402  (also fixes sys.path)

from gmail.review_queue import ReviewQueue, _category_default_action  # noqa: E402
from learning.user_rule_store import (  # noqa: E402
    UserRuleStore, body_keywords, get_user_rule_store, invalidate_user_rule_store, subject_tokens,
)


class Skip(Exception):
    pass


def skip(reason):
    try:
        import pytest
        pytest.skip(reason)
    except ImportError:
        raise Skip(reason)


def isolated(fn):
    """Run a test in its own empty HOME so rules/queue never leak between tests or into your real data."""
    @functools.wraps(fn)
    def wrapper():
        tmp = tempfile.mkdtemp(prefix="rules_test_")
        saved = {k: os.environ.get(k) for k in (
            "HOME", "USERPROFILE", "GMAIL_AGENT_DATA_DIR", "AGENT_DATA_DIR",
        )}
        os.environ["HOME"] = os.environ["USERPROFILE"] = tmp
        os.environ.pop("GMAIL_AGENT_DATA_DIR", None)
        os.environ.pop("AGENT_DATA_DIR", None)
        invalidate_user_rule_store()
        try:
            return fn()
        finally:
            invalidate_user_rule_store()
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            shutil.rmtree(tmp, ignore_errors=True)
    return wrapper


def rules():
    return get_user_rule_store().list_rules()


def rules_file() -> Path:
    return Path.home() / ".gmail_agent" / "cache" / "user_rules.json"


# ══════════════════════════════════════════════════════════════════════════════
#  RULE BUILDING
# ══════════════════════════════════════════════════════════════════════════════

@isolated
def test_subject_tokens_drop_volatile_words():
    """Numbers, months and filler words must not become part of a rule."""
    tokens = subject_tokens(S["bank_oct"]["subject"])      # "Your October 2026 statement is ready"
    assert "statement" in tokens and "ready" in tokens, tokens
    assert "october" not in tokens and "2026" not in tokens and "your" not in tokens, tokens


@isolated
def test_body_keywords_skip_boilerplate_urls_and_numbers():
    kws = body_keywords(S["bank_oct"]["body"])
    assert {"statement", "balance", "minimum"} <= set(kws), kws
    for noise in ("https", "unsubscribe", "reserved", "1204", "preferences", "alex"):   # "alex" = "Hello Alex,"
        assert noise not in kws, f"{noise!r} should not be a keyword: {kws}"


@isolated
def test_correction_creates_rule_with_real_address():
    r = correct(S["bank_oct"], "MARKETING", "FINANCE_STATEMENT")
    assert r["ok"] and r["rule_created"], r
    assert "statements@northbank.example" in r["summary"], r["summary"]       # the summary shown in Telegram
    (rule,) = rules()
    assert rule["sender_pattern"] == "statements@northbank.example"           # real address, not "NorthBank"
    assert rule["sender_alias"] == "northbank"                                # display name kept as an alias
    assert rule["category"] == "FINANCE_STATEMENT"
    assert rule["action"] == _category_default_action("FINANCE_STATEMENT")    # action comes from the category
    assert "statement" in rule["subject_tokens"] and "balance" in rule["body_keywords"]
    assert "northbank" not in rule["body_keywords"]                            # sender's own brand is wasted space
    assert "alex" not in rule["body_keywords"]                                 # recipient's name is in every email
    # resolved item keeps no email body
    assert ReviewQueue._load()["items"][S["bank_oct"]["id"]]["body"] == ""


@isolated
def test_recorrection_updates_same_rule_instead_of_duplicating():
    correct(S["bank_oct"], "MARKETING", "FINANCE_STATEMENT")
    dup = dict(S["bank_nov"], id="TEST_bank_oct_again")        # same sender, same-shaped subject
    correct(dup, "FINANCE_STATEMENT", "FINANCE_TRANSACTION")
    (rule,) = rules()                                           # still exactly one rule
    assert rule["category"] == "FINANCE_TRANSACTION" and rule["confirmations"] == 2, rule


@isolated
def test_same_category_creates_no_rule():
    enqueue_sample(S["bank_oct"], wrong_category="FINANCE_STATEMENT")
    r = ReviewQueue.resolve_with_result(S["bank_oct"]["id"], corrected_category="FINANCE_STATEMENT")
    assert r["ok"] and not r["rule_created"] and "unchanged" in r["reason"], r
    assert rules() == []


@isolated
def test_unknown_item_is_reported_not_faked():
    r = ReviewQueue.resolve_with_result("does-not-exist", corrected_category="MARKETING")
    assert not r["ok"] and r["reason"], r


@isolated
def test_protected_sender_marketing_correction_uses_read():
    if _category_default_action("MARKETING") != "READ":
        skip("MARKETING default action is not READ in this config")
    r = correct(S["lab_results"], "OTHER", "MARKETING")         # would auto-read lab results
    assert r["ok"] and r["rule_created"], r
    (rule,) = rules()
    assert rule["category"] == "MARKETING" and rule["action"] == "READ", rule


@isolated
def test_prescription_promotion_correction_is_learned_with_read():
    sample = {
        "id": "TEST_coop_prescriptions",
        "display": "Calgary Co-op",
        "from": "Calgary Co-op <no-reply@links.mycalgarycoop.com>",
        "subject": "Earn 3% on your prescriptions",
        "body": ("Did you know with your Calgary Co-op Membership you earn 3% patronage "
                 "on the full cost of prescriptions, even the portion covered by your insurance plan?"),
    }
    result = correct(sample, "HEALTHCARE", "MARKETING")
    assert result["ok"] and result["rule_created"], result
    invalidate_user_rule_store()
    hit = apply_to(sample)
    assert hit and hit["category"] == "MARKETING" and hit["action"] == "READ", hit


@isolated
def test_automatic_promotion_is_only_an_inactive_suggestion():
    for key in ("stream_1", "stream_2", "stream_3"):
        correct(S[key], "OTHER", "MARKETING")
    hit = apply_to(S["stream_other"])                           # wording shares nothing with the 3 taught
    assert hit is None, hit
    assert any(r.get("auto_promoted") for r in rules())
    suggestion = next(r for r in rules() if r.get("auto_promoted"))
    assert "Unconfirmed suggestion" in UserRuleStore.describe_rule(suggestion)
    for key in ("stream_1", "stream_2", "stream_3"):
        assert apply_to(S[key])["category"] == "MARKETING"


@isolated
def test_explicit_sender_wide_confirmation_activates_rule():
    for key in ("stream_1", "stream_2", "stream_3"):
        correct(S[key], "OTHER", "MARKETING")
    store = get_user_rule_store()
    sender = next(r["sender_pattern"] for r in rules() if r.get("auto_promoted"))
    store.add_rule(sender, "MARKETING", "READ", notes="User confirmed all messages from this sender")
    hit = apply_to(S["stream_other"])
    assert hit and hit["category"] == "MARKETING"
    assert not store.get_rule(hit["rule_id"]).get("auto_promoted")


@isolated
def test_unconfirmed_promotion_cannot_set_category_default():
    store = get_user_rule_store()
    with store._memory.edit("rules") as groups:
        groups["rules"]["suggestion"] = {
            "rule_id": "suggestion", "sender_pattern": "newsletter@example.com",
            "category": "MARKETING", "action": "DELETE", "auto_promoted": True,
        }
    assert store.get_default_action_for_category("MARKETING") is None


@isolated
def test_conflicting_correction_cancels_promotion():
    for key in ("stream_1", "stream_2", "stream_3"):
        correct(S[key], "OTHER", "MARKETING")
    dup = dict(S["stream_other"], id="TEST_stream_conflict")
    correct(dup, "MARKETING", "FINANCE_TRANSACTION")            # user says: this one is NOT marketing
    assert not any(r.get("auto_promoted") for r in rules())
    assert apply_to(dict(S["stream_other"], subject="Yet another unrelated subject", body="zzz")) is None


# ══════════════════════════════════════════════════════════════════════════════
#  RULE APPLYING
# ══════════════════════════════════════════════════════════════════════════════

@isolated
def test_similar_email_next_month_matches():
    """Taught on the October statement -> the November statement (new month, new numbers) is matched."""
    correct(S["bank_oct"], "MARKETING", "FINANCE_STATEMENT")
    hit = apply_to(S["bank_nov"])
    assert hit and hit["category"] == "FINANCE_STATEMENT", hit
    assert hit["action"] == _category_default_action("FINANCE_STATEMENT")
    assert hit["confidence"] == "exact_sender_and_subject", hit


@isolated
def test_match_without_raw_sender_uses_display_name_alias():
    """The old classify.py call (no raw_sender) must still work."""
    from learning.graph_integration import check_user_rules
    correct(S["bank_oct"], "MARKETING", "FINANCE_STATEMENT")
    b = S["bank_nov"]
    hit = check_user_rules(b["display"], b["subject"], b["body"])
    assert hit and hit["category"] == "FINANCE_STATEMENT", hit


@isolated
def test_other_address_same_domain_needs_strong_evidence():
    correct(S["bank_oct"], "MARKETING", "FINANCE_STATEMENT")
    hit = apply_to(S["bank_other_address"])                     # alerts@mail.northbank.example, same kind of mail
    assert hit and hit["confidence"] == "sender_domain_and_subject", hit
    assert apply_to(S["bank_other_address_unrelated"]) is None  # same domain, security alert -> LLM decides


@isolated
def test_unrelated_mail_from_same_sender_is_not_swallowed():
    correct(S["bank_oct"], "MARKETING", "FINANCE_STATEMENT")
    assert apply_to(S["bank_unrelated_same_sender"]) is None


@isolated
def test_shipping_rule_does_not_swallow_marketing_from_same_sender():
    correct(S["shop_ship_1"], "MARKETING", "SHIPPING_UPDATE")
    hit = apply_to(S["shop_ship_2"])
    assert hit and hit["category"] == "SHIPPING_UPDATE", hit
    assert apply_to(S["shop_promo"]) is None


@isolated
def test_other_company_with_same_words_does_not_match():
    correct(S["bank_oct"], "MARKETING", "FINANCE_STATEMENT")
    assert apply_to(S["otherbank_same_words"]) is None


@isolated
def test_generic_domain_never_matches_a_stranger():
    correct(S["friend_lunch"], "MARKETING", "OTHER")
    hit = apply_to(S["friend_lunch_next"])                      # same person, similar subject
    assert hit and hit["category"] == "OTHER", hit
    assert apply_to(S["stranger_lunch"]) is None                # another gmail.com user, same words


@isolated
def test_latest_correction_wins():
    correct(S["bank_oct"], "MARKETING", "FINANCE_STATEMENT")
    correct(dict(S["bank_nov"], id="TEST_bank_fix"), "FINANCE_STATEMENT", "FINANCE_TRANSACTION")
    hit = apply_to(S["bank_nov"])
    assert hit and hit["category"] == "FINANCE_TRANSACTION", hit


@isolated
def test_specific_rule_beats_bare_sender_rule():
    store = get_user_rule_store()
    store.add_rule("statements@northbank.example", "OTHER", "KEEP")           # bare: everything from this sender
    correct(S["bank_oct"], "MARKETING", "FINANCE_STATEMENT")                  # specific: statements
    assert apply_to(S["bank_nov"])["category"] == "FINANCE_STATEMENT"         # specific wins where it applies
    assert apply_to(S["bank_unrelated_same_sender"])["category"] == "OTHER"   # bare covers the rest


@isolated
def test_legacy_learning_file_is_ignored_and_preserved():
    print("TEST: Legacy learning files are not imported")
    print("EXPECTED: No rule matches and the old file remains unchanged")
    legacy = {"rules": [{
        "rule_id": "rule_old", "sender_pattern": "no-reply@shopsphere.example", "match_scope": "exact_sender",
        "subject_pattern": r"Your\ order\ \#\d+\ has\ shipped", "keywords": ["order", "shipped"],
        "category": "SHIPPING_UPDATE", "action": "READ",
        "created": "2025-10-26T00:00:00", "last_updated": "2025-10-26T00:00:00", "uses": 0}], "stats": {}}
    rules_file().parent.mkdir(parents=True, exist_ok=True)
    rules_file().write_text(json.dumps(legacy))
    invalidate_user_rule_store()
    assert apply_to(S["shop_ship_2"]) is None
    assert json.loads(rules_file().read_text()) == legacy
    print("RESULT: No imported rule; legacy JSON preserved")


@isolated
def test_peek_does_not_count_usage_but_real_match_does():
    correct(S["bank_oct"], "MARKETING", "FINANCE_STATEMENT")
    store = get_user_rule_store()
    b = S["bank_nov"]
    store.match(b["display"], b["subject"], b["body"], raw_sender=b["from"], record_usage=False)
    assert store.list_rules()[0]["uses"] == 0
    store.match(b["display"], b["subject"], b["body"], raw_sender=b["from"])
    assert store.list_rules()[0]["uses"] == 1


@isolated
def test_external_write_is_picked_up_without_restart():
    a = get_user_rule_store()                                   # "process A"
    UserRuleStore().add_rule("news@paper.example", "MARKETING", "READ",   # "process B" writes the file
                             subject_tokens=["daily", "briefing"], body_keywords=["headlines"])
    hit = a.match("Paper", "Daily briefing", "headlines", raw_sender="news@paper.example")
    assert hit and hit.category == "MARKETING"


@isolated
def test_stale_flush_cannot_erase_new_rule():
    a = get_user_rule_store()
    UserRuleStore().add_rule("news@paper.example", "MARKETING", "READ", subject_tokens=["daily"])
    a.flush()                                                   # A's stale view must not overwrite B's rule
    assert any(r["sender_pattern"] == "news@paper.example" for r in UserRuleStore().list_rules())


# ══════════════════════════════════════════════════════════════════════════════

def _run_all():
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    passed = failed = skipped = 0
    for name, fn in tests:
        label = (fn.__doc__ or name).strip().splitlines()[0]
        try:
            fn()
            print(f"PASS  {name}")
            passed += 1
        except Skip as e:
            print(f"SKIP  {name}  ({e})")
            skipped += 1
        except AssertionError as e:
            print(f"FAIL  {name}\n      {label}\n      -> {e}")
            failed += 1
        except Exception as e:                                  # noqa: BLE001
            print(f"ERROR {name}: {type(e).__name__}: {e}")
            failed += 1
    print(f"\n{passed} passed, {failed} failed, {skipped} skipped")
    return 1 if failed else 0


if __name__ == "__main__":
    logging_off = __import__("logging").disable(__import__("logging").CRITICAL)
    sys.exit(_run_all())
