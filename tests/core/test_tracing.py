"""Span tree of an Agent run: parents across threads and tasks, payloads, failures, no-op outside a run."""
import asyncio
import json
import math

import pytest

from core import tracing


class Collect:
    def __init__(self):
        self.rows, self.blobs = [], {}

    def span_finished(self, row, blobs):
        self.rows.append(row)
        self.blobs.update(blobs)

    def by_name(self, name):
        return next(r for r in self.rows if r["name"] == name)


def test_outside_a_run_every_call_is_a_no_op():
    assert not tracing.current()
    with tracing.span("tool_call", "query") as span:
        span.input({"a": 1})
        span.fail("boom")
    assert span is tracing.NULL
    assert tracing.traced("pipeline_step", "plan", None, lambda x: x + 1)(1) == 2


def test_children_nest_across_threads_and_tasks_and_record_payloads():
    sink = Collect()
    root = tracing.root(sink, "run-1", "agent_run")

    def model_call():
        with tracing.span("llm_call", "agent") as span:
            span.input_messages([{"role": "user", "content": "问"}, {"role": "user", "content": "问"}])
            span.output({"content": "答"})

    async def tool():
        with tracing.span("tool_call", "query") as span:
            await asyncio.to_thread(model_call)       # a model call inside a tool nests under it
            span.output({"ok": True})

    async def run():
        round_span = tracing.start("round", "round 1", root, round_no=1)
        with tracing.activate(round_span):             # gather copies the context into each task
            await asyncio.gather(tool(), tool())
        await asyncio.to_thread(tracing.within(round_span, model_call))
        round_span.end()
        root.end()

    asyncio.run(run())
    rows = {r["span_id"]: r for r in sink.rows}
    round_row = sink.by_name("round 1")
    tools = [r for r in sink.rows if r["kind"] == "tool_call"]
    calls = [r for r in sink.rows if r["kind"] == "llm_call"]
    assert len(tools) == 2 and len(calls) == 3
    assert all(r["parent_id"] == round_row["span_id"] for r in tools)
    assert sorted(rows[r["parent_id"]]["kind"] for r in calls) == ["round", "tool_call", "tool_call"]
    assert round_row["parent_id"] == sink.by_name("agent_run")["span_id"]
    assert all(r["run_id"] == "run-1" and r["round_no"] == 1 for r in tools + calls)
    # the same message stored once, referenced twice
    refs = calls[0]["input_ref"]["messages"]
    assert refs[0] == refs[1] and json.loads(sink.blobs[refs[0]])["content"] == "问"


def test_an_exception_marks_the_span_failed_and_still_propagates():
    sink = Collect()
    root = tracing.root(sink, "run-1", "agent_run")
    with pytest.raises(ValueError):
        with tracing.span("tool_call", "query", root):
            raise ValueError("坏参数")
    row = sink.by_name("query")
    assert row["status"] == "error"
    assert row["attrs"]["error_type"] == "ValueError" and row["attrs"]["error"] == "坏参数"


def test_payloads_are_json_safe_scrubbed_and_bounded(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-very-secret-value")
    sha, text = tracing.blob({"x": math.nan, "key": "sk-very-secret-value", "max_tokens": 1})
    data = json.loads(text)
    assert data == {"key": "[已脱敏]", "max_tokens": 1, "x": None}
    _, long_text = tracing.blob("字" * (tracing.MAX_BLOB_CHARS + 10))
    assert json.loads(long_text)["truncated"] is True


def test_a_failing_recorder_never_breaks_the_traced_work():
    class Broken:
        def span_finished(self, row, blobs):
            raise RuntimeError("db down")

    root = tracing.root(Broken(), "run-1", "agent_run")
    with tracing.span("tool_call", "query", root) as span:
        span.output({"ok": True})
    root.end()
    root.end()                                         # idempotent
