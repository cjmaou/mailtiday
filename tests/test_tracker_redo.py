from __future__ import annotations

import json
import threading

import pytest

from gmail.account_manager import UnifiedTracker
from gmail.fetch import create_fetch_node


@pytest.fixture(autouse=True)
def tracker_file(tmp_path, monkeypatch):
    path = tmp_path / "tracker_email.json"
    monkeypatch.setattr(UnifiedTracker, "get_path", staticmethod(lambda: path))
    return path


def run(unread, items=None, complete=True, scope="a@x.com"):
    """One agent run: reconcile, then record results for the ids returned."""
    todo = UnifiedTracker.reconcile(scope, unread, complete)
    done = [i for i in (items if items is not None else [{"id": u, "action": "READ"} for u in unread])
            if i["id"] in todo]
    UnifiedTracker.record_results(scope, done)
    return todo


def keep(*ids):
    return [{"id": i, "action": "KEEP"} for i in ids]


def read(*ids):
    return [{"id": i, "action": "READ"} for i in ids]


def test_first_run_processes_everything():
    assert run(["1", "2", "3"]) == {"1", "2", "3"}


def test_kept_unread_not_reprocessed():
    assert run(["1"], keep("1")) == {"1"}
    assert run(["1"], keep("1")) == set()
    assert run(["1"], keep("1")) == set()


def test_read_then_unread_is_redo():
    run(["1"], keep("1"))
    assert run([]) == set()          # user read it
    assert run(["1"], read("1")) == {"1"}


def test_agent_read_then_user_unread_is_redo():
    run(["1"], read("1"))
    assert run([]) == set()
    assert run(["1"], keep("1")) == {"1"}


def test_reviewed_not_reprocessed_until_redo():
    run(["1"], keep("1"))
    UnifiedTracker.mark_reviewed("1", scope="a@x.com")
    assert run(["1"]) == set()
    assert run([]) == set()
    assert run(["1"]) == {"1"}


def test_review_of_agent_read_email_then_mark_new_is_redo():
    run(["1"], read("1"))
    assert run([]) == set()              # agent marked it read, and it left UNSEEN
    UnifiedTracker.mark_reviewed("1", scope="a@x.com")
    assert run(["1"]) == {"1"}           # user sets it back to NEW with no run in between


def test_review_right_after_agent_read_without_intervening_run():
    run(["1"], read("1"))
    UnifiedTracker.mark_reviewed("1", scope="a@x.com")
    assert run(["1"]) == {"1"}


def test_agent_read_email_unread_again_is_redo_even_without_a_gap_run():
    run(["1"], read("1"))
    assert run(["1"], read("1")) == {"1"}   # inbox says unread: it wins over the tracker


def test_truncated_list_causes_no_false_redo():
    run(["1", "2"], keep("1", "2"))
    assert run(["2"], complete=False) == set()   # "1" absent only because list was capped
    assert run(["1", "2"]) == set()


def test_two_accounts_same_uid_do_not_collide():
    run(["7"], keep("7"), scope="a@x.com")
    assert run(["7"], keep("7"), scope="b@x.com") == {"7"}
    assert run(["7"], scope="a@x.com") == set()
    assert run(["7"], scope="b@x.com") == set()


def test_legacy_format_migrates(tracker_file):
    tracker_file.write_text(json.dumps({"emails": {"5": "1700000000"}}))
    assert run(["5"]) == set()       # skipped while unread
    assert run([]) == set()          # read -> seen
    assert run(["5"], keep("5")) == {"5"}
    keys = json.loads(tracker_file.read_text())["emails"]
    assert "5" not in keys and "a@x.com|5" in keys


@pytest.mark.parametrize("content", ["", "{not json", "[1, 2]", '{"emails": []}'])
def test_corrupt_tracker_degrades_to_processing(tracker_file, content):
    tracker_file.write_text(content)
    assert run(["1"]) == {"1"}


def test_concurrent_record_results_lose_nothing(tracker_file):
    threads = [threading.Thread(target=UnifiedTracker.record_results,
                                args=("a@x.com", [{"id": str(i), "action": "KEEP"}]))
               for i in range(30)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(json.loads(tracker_file.read_text())["emails"]) == 30


def test_fetch_cap_applies_after_skipping():
    unread = [str(i) for i in range(1, 14)]
    run(unread[:10], keep(*unread[:10]))

    class View:
        def fetch_all_unread(self):
            todo = UnifiedTracker.reconcile("a@x.com", unread, True)
            return [{"id": i, "Subject": "s", "From": "f"} for i in unread if i in todo]

    state = create_fetch_node(View())({"max_results": 3})
    assert sorted(m["id"] for m in state["raw_messages"]) == ["11", "12", "13"]
