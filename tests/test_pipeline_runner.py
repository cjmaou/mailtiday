"""GmailPipeline: the plain sequential runner that replaced the LangGraph StateGraph."""
from __future__ import annotations

import pytest

from gmail.graph import GmailPipeline, build_unified_gmail_graph
from gmail.state import create_initial_state

EXPECTED_STEPS = ["fetch", "classify", "download", "generate", "process", "unimportant", "keep", "collect"]


def test_steps_run_in_declared_order():
    calls = []

    def step(name):
        return lambda state: calls.append(name) or {}

    pipe = GmailPipeline([(n, step(n)) for n in ("a", "b", "c")])
    pipe.invoke(create_initial_state())
    assert calls == ["a", "b", "c"]
    assert pipe.step_names == ["a", "b", "c"]


def test_each_step_sees_previous_updates_and_later_wins():
    seen = {}

    def one(state):
        return {"scanned": 1, "status": "one"}

    def two(state):
        seen["scanned"] = state["scanned"]
        return {"status": "two"}

    final = GmailPipeline([("one", one), ("two", two)]).invoke(create_initial_state())
    assert seen["scanned"] == 1
    assert final["status"] == "two" and final["scanned"] == 1


def test_untouched_keys_are_preserved():
    final = GmailPipeline([("noop", lambda s: {})]).invoke(create_initial_state(7))
    assert final == dict(create_initial_state(7))


def test_none_return_is_treated_as_no_update():
    final = GmailPipeline([("n", lambda s: None)]).invoke(create_initial_state())
    assert final["max_results"] == 50


def test_undeclared_keys_are_not_silently_dropped():
    final = GmailPipeline([("x", lambda s: {"total_emails": 3, "error": "boom"})]).invoke(create_initial_state())
    assert final["total_emails"] == 3 and final["error"] == "boom"


def test_invoke_does_not_mutate_the_initial_state():
    initial = create_initial_state()
    GmailPipeline([("x", lambda s: {"scanned": 9})]).invoke(initial)
    assert initial["scanned"] == 0


def test_empty_pipeline_returns_a_copy_of_the_state():
    initial = create_initial_state()
    final = GmailPipeline([]).invoke(initial)
    assert final == dict(initial) and final is not initial


def test_partial_state_is_accepted():
    final = GmailPipeline([("x", lambda s: {"scanned": s.get("scanned", 0) + 1})]).invoke({"max_results": 1})
    assert final == {"max_results": 1, "scanned": 1}


def test_a_failing_step_propagates_and_stops_the_pipeline():
    calls = []

    def boom(state):
        raise RuntimeError("step failed")

    pipe = GmailPipeline([("a", lambda s: calls.append("a") or {}), ("boom", boom),
                          ("c", lambda s: calls.append("c") or {})])
    with pytest.raises(RuntimeError, match="step failed"):
        pipe.invoke(create_initial_state())
    assert calls == ["a"]


def test_unified_api_captures_a_step_exception_as_an_error_result():
    """UnifiedGmailAPI.run owns error handling (same behaviour as before the refactor)."""
    from types import SimpleNamespace
    from gmail.gmail_orchestrator import UnifiedGmailAPI

    class Agent:
        service = None

    class Llm:
        def generate(self, *a, **k):
            return ""

    api = UnifiedGmailAPI(SimpleNamespace(receipts_dir="."), Agent(), None, Llm())

    class Broken:
        def invoke(self, state):
            raise RuntimeError("kaput")

    api._graph = Broken()
    result = api.run(5)
    assert result["status"] == "error" and "kaput" in result["message"]
    assert api.run(5)["status"] == "error"          # lock was released


def test_build_returns_the_eight_step_linear_pipeline():
    from types import SimpleNamespace

    class Llm:
        def generate(self, *a, **k):
            return ""

    pipe = build_unified_gmail_graph(object(), None, Llm(), SimpleNamespace(receipts_dir="."))
    assert isinstance(pipe, GmailPipeline)
    assert pipe.step_names == EXPECTED_STEPS
    assert callable(pipe.invoke)
