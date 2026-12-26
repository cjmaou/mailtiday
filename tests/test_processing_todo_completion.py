import json

from gmail.preprocessor import preprocess_email
from gmail.processed_tracker import ProcessedEmailTracker
from gmail.safety import dmarc_failure_reason


def test_preprocessor_preserves_double_dash_content():
    result = preprocess_email(
        {"id": "1"},
        subject="Test",
        raw_sender="sender@example.com",
        raw_body="Before -- after the separator",
    )
    assert "Before -- after" in result["body"]


def test_explicit_dmarc_failure_is_detected():
    msg = {"payload": {"headers": [
        {"name": "Authentication-Results", "value": "mx.google.com; dmarc=fail header.from=example.com"}
    ]}}
    assert dmarc_failure_reason(msg) == "sender:dmarc-failed"


def test_processed_tracker_atomic_save(tmp_path, monkeypatch):
    from gmail import processed_tracker

    monkeypatch.setattr(processed_tracker, "get_settings", lambda: type("S", (), {
        "processed_emails": tmp_path / "tracker.json"
    })())
    tracker = ProcessedEmailTracker(retention_days=7)
    tracker.mark_processed("mail-1")
    assert json.loads(tracker.cache_file.read_text())["emails"]
    assert not tracker.cache_file.with_suffix(tracker.cache_file.suffix + ".tmp").exists()
