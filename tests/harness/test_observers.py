"""The metrics observer (harness/observers.py): engine events become the Monitor page's counters."""
import asyncio
from types import SimpleNamespace

import pytest

import tools.agent_runs as agent_runs
from core import llm as llm_module, metrics
from harness import loop, run_trace, trajectory


def _chunk(content):
    from openai.types.chat import ChatCompletionChunk
    return ChatCompletionChunk.model_validate({
        "id": "c", "object": "chat.completion.chunk", "created": 0, "model": "m",
        "choices": [{"index": 0, "delta": {"content": content}, "finish_reason": None}]})


def _delta(before, after):
    counters = ("sessions", "session_ends", "tool_calls", "escalates")
    return ({k: after["counters"].get(k, 0) - before["counters"].get(k, 0) for k in counters},
            {k: after["funnel"][k] - before["funnel"][k] for k in after["funnel"]})


def _row(text):
    """The registry keys its session table by session id but shows only the rows, so a test
    finds its own row by the question it asked."""
    return next(s for s in metrics.snapshot()["sessions"] if s["text"] == text[:60])


@pytest.fixture
def one_round(monkeypatch):
    """run_agent_stream wired to a model that answers in one round, without tools or a run store."""
    monkeypatch.setattr(agent_runs, "new_recorder", lambda *a, **k: None)
    monkeypatch.setattr(trajectory, "open_turn", lambda *a: (lambda *b: None))
    monkeypatch.setattr(loop, "build_system_prompt", lambda: "系统")

    def drive(text, trace=None):
        client = llm_module.LLMClient(purpose="agent")
        fake = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
            create=lambda **kwargs: iter([_chunk("好的")]))))
        fake.with_options = lambda **options: fake
        client.client = fake
        monkeypatch.setattr(llm_module, "get_agent_llm", lambda **kw: client)
        frames = []

        async def go():
            async for event in loop.run_agent_stream(text, None, lambda event, data: event,
                                                     fast_lane=False, use_subagent=False, trace=trace):
                frames.append(event)
        asyncio.run(go())
        return frames
    return drive


def test_engine_events_are_recorded_once_each_however_often_install_runs():
    from harness import observers

    before = metrics.snapshot()
    observers.install()
    observers.install()
    trace = run_trace.RunTrace(None, "茅台营收", session_id="s-ctx")
    trace.ctx.emit("run/start", session_id="s-ctx", text="茅台营收", path="subagent")
    trace.ctx.emit("round", session_id="s-ctx", round_no=1)
    trace.ctx.emit("tool", session_id="s-ctx", tool="query_financials", ok=True, ms=12)
    trace.ctx.emit("escalate", session_id="s-ctx", reason="需要全工具")
    trace.finish("completed", "answered")

    counters, funnel = _delta(before, metrics.snapshot())
    assert counters == {"sessions": 1, "session_ends": 1, "tool_calls": 1, "escalates": 1}
    assert funnel == {"fast": 0, "subagent": 1, "full": 0}
    assert _row("茅台营收")["status"] == "done"


def test_a_cancelled_run_closes_its_session_instead_of_leaving_it_running():
    before = metrics.snapshot()
    trace = run_trace.RunTrace(None, "查一下", session_id="s-cancel")
    trace.ctx.emit("run/start", session_id="s-cancel", text="查一下", path="full")
    assert _row("查一下")["status"] == "running"
    trace.finish("cancelled", "user_cancelled")
    assert _row("查一下")["status"] != "running"
    assert _delta(before, metrics.snapshot())[0]["session_ends"] == 1


def test_a_failed_run_keeps_a_short_reason_in_the_event_stream():
    trace = run_trace.RunTrace(None, "炸了", session_id="s-fail")
    trace.ctx.emit("run/start", session_id="s-fail", text="炸了", path="full")
    trace.finish("failed", "error", error="RuntimeError: " + "x" * 500)
    ended = [e for e in metrics.snapshot()["events"]
             if e["event"] == "session_end" and e.get("session_id") == "s-fail"]
    assert len(ended) == 1 and ended[0]["ok"] is False
    assert ended[0]["error"].startswith("RuntimeError:") and len(ended[0]["error"]) == 120


def test_the_loop_drives_the_registry_through_the_run_scope(one_round):
    before = metrics.snapshot()
    frames = one_round("早上好")
    assert frames[0] == "stage" and set(frames[1:]) == {"delta"}
    counters, funnel = _delta(before, metrics.snapshot())
    assert counters == {"sessions": 1, "session_ends": 1, "tool_calls": 0, "escalates": 0}
    assert funnel == {"fast": 0, "subagent": 0, "full": 1}
    row = _row("早上好")
    assert row["status"] == "done" and row["rounds"] == 1


def test_subscribers_follow_a_run_the_loop_drives_and_are_released_with_it(one_round):
    trace = run_trace.RunTrace(None, "晚上好")
    seen = []
    trace.ctx.on("frame", lambda *args: seen.append(args))
    frames = one_round("晚上好", trace)
    assert frames[0] == "stage" and set(frames[1:]) == {"delta"}
    # A subscriber sees what the generator yields plus the two closing frames only the trace emits
    assert [(seq, kind) for seq, kind, _ in seen] == [
        *enumerate(frames, 1), (len(frames) + 1, "run_finished"), (len(frames) + 2, "done")]
    assert trace.finished and trace.ctx.emit("frame", 99, "delta", {}) == 0
