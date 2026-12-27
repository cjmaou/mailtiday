import logging
import re
from email.message import EmailMessage

from gmail.rule_engine import RuleEngine, Rule, domain_in, matches
from gmail.generate_gate import GenerateGate, _dmarc_pass, _sender
from gmail.ml_classifier import CategoryClassifier
from utils.logging_setup import setup_logging, RedactingFormatter


def test_rule_engine_first_match_and_trace():
    engine = RuleEngine("test", [
        Rule("municipal", [matches(re.compile(r"garbage", re.I), "subject")], {"category": "GOVERNMENT"}, "municipal"),
        Rule("catchall", [], {"category": "NEEDS_REVIEW"}, "fallback"),
    ])
    hit = engine.evaluate({"subject": "Garbage collection change"})
    assert hit.rule_id == "municipal"
    assert hit.outcome == {"category": "GOVERNMENT"}


def test_generate_gate_does_not_generate_for_missing_dmarc():
    gate = GenerateGate(account_id="stand-in-test")
    msg = {"payload": {"headers": [
        {"name": "From", "value": "merchant@example.com"},
        {"name": "Subject", "value": "Receipt $12.34"},
        {"name": "Authentication-Results", "value": "mx.google.com; dmarc=fail header.from=example.com"},
    ]}}
    item = {"id": "1", "msg": msg, "primary_category": "FINANCE_EXPENSE", "action": "generate", "amount": 12.34,
            "vendor": "Merchant", "date": "", "reason": "test"}
    held = gate.apply(item, "Receipt $12.34", "Charged $12.34")
    assert held["action"] == "keep"
    assert held["needs_review"] is True
    assert "generate_gate:" in held["review_reason"]


def test_generate_gate_dmarc_helper_accepts_matching_sender():
    msg = EmailMessage()
    msg["Authentication-Results"] = "mx.google.com; dmarc=pass header.from=example.com"
    assert _dmarc_pass(msg, "example.com") is True


def test_ml_classifier_abstains_with_no_training():
    classifier = CategoryClassifier(account_id="stand-in-empty")
    assert classifier.predict("unknown@example.test", "Unknown", "Nothing known") is None


def test_logging_setup_redacts_email_and_money(tmp_path):
    formatter = RedactingFormatter("%(message)s")
    record = logging.LogRecord("test", logging.INFO, __file__, 1,
                               "mail person@example.com paid $123.45; "
                               "https://accounts.google.com/AccountChooser?Email=3Dhyaubry@gmail", (), None)
    text = formatter.format(record)
    assert "person@example.com" not in text
    assert "$123.45" not in text
    assert "Email=3Dhyaubry@gmail" not in text
    assert "Email=[REDACTED]" in text
    configured_log = setup_logging(tmp_path / "mailtiday.log")
    assert configured_log == tmp_path / "mailtiday.log"
    assert configured_log.exists()
    logging.getLogger().setLevel(logging.INFO)
    logging.getLogger("mailtiday.email").info("logging setup verification person@example.com")
    for handler in logging.getLogger().handlers:
        handler.flush()
    assert "logging setup verification" in configured_log.read_text(encoding="utf-8")


def test_pairing_owner_is_never_implicit(tmp_path, monkeypatch):
    from utils import telegram_pairing
    monkeypatch.setattr(telegram_pairing, "get_secret", lambda name: "")
    monkeypatch.setattr(telegram_pairing, "CODE_FILE", tmp_path / "pairing-code.txt")
    pairing = telegram_pairing.Pairing()
    assert pairing.is_owner("123") is False
    assert pairing.claim("123", "wrong") is False
