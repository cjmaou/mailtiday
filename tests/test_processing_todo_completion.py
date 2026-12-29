import json
from types import SimpleNamespace

from gmail.fetch import create_fetch_node
from gmail.collect import collect_results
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


def test_tracker_scopes_uid_to_account_and_uidvalidity(tmp_path, monkeypatch):
    from gmail import processed_tracker
    monkeypatch.setattr(processed_tracker, "get_settings", lambda: SimpleNamespace(
        processed_emails=tmp_path / "tracker.json"
    ))
    tracker = ProcessedEmailTracker()
    assert tracker.claim("first@example.com", "7", uidvalidity="10", now=100)
    tracker.mark_done("first@example.com", "7", uidvalidity="10", now=101)
    assert not tracker.should_process("first@example.com", "7", uidvalidity="10", now=102)
    assert tracker.should_process("second@example.com", "7", uidvalidity="10", now=102)
    assert tracker.should_process("first@example.com", "7", uidvalidity="11", now=102)


def test_tracker_retries_with_backoff_then_waits_for_review(tmp_path, monkeypatch):
    from gmail import processed_tracker
    monkeypatch.setattr(processed_tracker, "get_settings", lambda: SimpleNamespace(
        processed_emails=tmp_path / "tracker.json"
    ))
    tracker = ProcessedEmailTracker()
    assert tracker.claim("a@example.com", "1", now=100)
    tracker.mark_failed("a@example.com", "1", now=100)
    assert not tracker.should_process("a@example.com", "1", now=159)
    assert tracker.should_process("a@example.com", "1", now=160)

    assert tracker.claim("a@example.com", "1", now=160)
    tracker.mark_failed("a@example.com", "1", now=160)
    assert tracker.should_process("a@example.com", "1", now=460)
    assert tracker.claim("a@example.com", "1", now=460)
    tracker.mark_failed("a@example.com", "1", now=460)
    assert not tracker.should_process("a@example.com", "1", now=10000)
    document = json.loads(tracker.cache_file.read_text())
    assert next(iter(document["entries"].values()))["state"] == "waiting_review"


def test_tracker_keeps_terminal_records_when_cleanup_runs(tmp_path, monkeypatch):
    from gmail import processed_tracker
    monkeypatch.setattr(processed_tracker, "get_settings", lambda: SimpleNamespace(
        processed_emails=tmp_path / "tracker.json"
    ))
    tracker = ProcessedEmailTracker(retention_days=1)
    assert tracker.claim("a@example.com", "1", now=100)
    tracker.mark_done("a@example.com", "1", now=101)
    assert tracker.cleanup_old() == 0
    assert not tracker.should_process("a@example.com", "1", now=10_000_000)


def test_force_claim_reprocesses_terminal_record_but_respects_active_lease(tmp_path, monkeypatch):
    from gmail import processed_tracker
    monkeypatch.setattr(processed_tracker, "get_settings", lambda: SimpleNamespace(
        processed_emails=tmp_path / "tracker.json"
    ))
    tracker = ProcessedEmailTracker()
    assert tracker.claim("a@example.com", "1", now=100)
    tracker.mark_done("a@example.com", "1", now=101)
    assert not tracker.claim("a@example.com", "1", now=102)
    assert tracker.claim("a@example.com", "1", now=103, force=True)

    assert tracker.claim("a@example.com", "2", now=200)
    assert not tracker.claim("a@example.com", "2", now=201, force=True)


def test_fetch_and_collect_skip_already_completed_unread_message(tmp_path, monkeypatch):
    from gmail import processed_tracker
    monkeypatch.setattr(processed_tracker, "get_settings", lambda: SimpleNamespace(
        processed_emails=tmp_path / "tracker.json"
    ))
    monkeypatch.setattr(processed_tracker, "_tracker", None)
    message = {"id": "55", "From": "sender@example.com", "Subject": "Notice"}
    adapter = SimpleNamespace(email="a@example.com", fetch_all_unread=lambda: [message])
    fetched = create_fetch_node(adapter)({"max_results": 10})
    assert [item["id"] for item in fetched["raw_messages"]] == ["55"]

    result = collect_results({
        **fetched,
        "classified": [{
            "id": "55", "msg": message, "sender": "sender@example.com", "subject": "Notice",
            "category": "MARKETING", "primary_category": "MARKETING", "action": "read",
            "marked_read": False, "needs_review": False,
        }],
    })
    assert result["scanned"] == 1
    assert create_fetch_node(adapter)({"max_results": 10})["raw_messages"] == []


def test_fetch_claim_waiting_review_message_only_once(tmp_path, monkeypatch):
    from gmail import processed_tracker
    monkeypatch.setattr(processed_tracker, "get_settings", lambda: SimpleNamespace(
        processed_emails=tmp_path / "tracker.json"
    ))
    monkeypatch.setattr(processed_tracker, "_tracker", None)
    message = {"id": "56", "From": "sender@example.com", "Subject": "Needs review"}
    adapter = SimpleNamespace(email="a@example.com", fetch_all_unread=lambda: [message])
    fetch = create_fetch_node(adapter)
    fetched = fetch({"max_results": 10})
    collect_results({
        **fetched,
        "classified": [{
            "id": "56", "msg": message, "sender": "sender@example.com", "subject": "Needs review",
            "category": "UNKNOWN", "primary_category": "UNKNOWN", "action": "keep",
            "needs_review": True, "review_reason": "Unverified",
        }],
    })
    assert fetch({"max_results": 10})["raw_messages"] == []


def test_recent_reprocess_filters_window_and_force_claims_tracked_mail(tmp_path, monkeypatch):
    from gmail import processed_tracker
    monkeypatch.setattr(processed_tracker, "get_settings", lambda: SimpleNamespace(
        processed_emails=tmp_path / "tracker.json"
    ))
    monkeypatch.setattr(processed_tracker, "_tracker", None)
    tracker = ProcessedEmailTracker()
    assert tracker.claim("a@example.com", "recent", now=100)
    tracker.mark_done("a@example.com", "recent", now=101)

    cutoff = 1_700_000_000.0
    recent = {"id": "recent", "_mailtiday_received_at": cutoff + 30}
    old = {"id": "old", "_mailtiday_received_at": cutoff - 1}
    adapter = SimpleNamespace(email="a@example.com", fetch_recent=lambda since: [recent, old])
    fetched = create_fetch_node(adapter)({"max_results": 10, "reprocess_since": cutoff})

    assert [item["id"] for item in fetched["raw_messages"]] == ["recent"]
    assert fetched["tracker_account"] == "a@example.com"
    tracker._load()
    key = tracker._key("a@example.com", "INBOX", "", "recent")
    assert tracker._entries[key]["state"] == "processing"
    assert tracker._entries[key]["attempts"] == 2


def test_tracker_filter_runs_before_fetch_limit(tmp_path, monkeypatch):
    from gmail import processed_tracker
    monkeypatch.setattr(processed_tracker, "get_settings", lambda: SimpleNamespace(
        processed_emails=tmp_path / "tracker.json"
    ))
    monkeypatch.setattr(processed_tracker, "_tracker", None)
    tracker = ProcessedEmailTracker()
    tracker.claim("a@example.com", "3")
    tracker.mark_done("a@example.com", "3")
    messages = [{"id": str(uid), "Date": "Mon, 01 Jan 2024 00:00:00 +0000"} for uid in (1, 2, 3)]
    adapter = SimpleNamespace(email="a@example.com", fetch_all_unread=lambda: messages)

    result = create_fetch_node(adapter)({"max_results": 2})

    assert [message["id"] for message in result["raw_messages"]] == ["2", "1"]
