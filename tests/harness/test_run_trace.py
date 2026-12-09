"""The run record of one question: span tree, event log, totals and how the run ended."""
import asyncio
import json
from types import SimpleNamespace

import pytest

import tools.agent_runs as agent_runs
from core import llm as llm_module
from harness import loop, run_trace, trajectory


def _chunk(content=None, calls=(), usage=None):
    from openai.types.chat import ChatCompletionChunk
    return ChatCompletionChunk.model_validate({
        "id": "c", "object": "chat.completion.chunk", "created": 0, "model": "m",
        "choices": [{"index": 0, "delta": {"content": content, "tool_calls": list(calls)},
                     "finish_reason": None}],
        "usage": usage,
    })


def _tool_round(rid):
    return [_chunk(calls=[{"index": 0, "id": f"call_{rid}", "type": "function",
                           "function": {"name": "read_report",
                                        "arguments": json.dumps({"report_id": rid})}}]),
            _chunk(usage={"prompt_tokens": 100, "completion_tokens": 5, "total_tokens": 105})]


@pytest.fixture
def recorded(monkeypatch):
    """run_agent_stream wired to a fake model and fake tools; records land in `items`."""
    items = []
    monkeypatch.setattr(trajectory, "open_turn", lambda *a: (lambda *b: None))
    monkeypatch.setattr(agent_runs, "new_recorder",
                        lambda session_id, text, scope=None, versions=None, run_id=None:
                        agent_runs.RunRecorder(items.append, session_id, text, scope, versions, run_id))
    monkeypatch.setattr(run_trace, "versions", lambda: {"commit": "abc"})
    monkeypatch.setattr(loop, "build_system_prompt", lambda: "系统")

    def setup(rounds, tool=None):
        client = llm_module.LLMClient(purpose="agent")
        fake = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
            create=lambda **kwargs: iter(rounds.pop(0)))))
        fake.with_options = lambda **options: fake
        client.client = fake
        monkeypatch.setattr(llm_module, "get_agent_llm", lambda **kw: client)
        monkeypatch.setattr("harness.mcp.bridge.openai_tools",
                            lambda include_write=False: [{"type": "function",
                                                          "function": {"name": "read_report"}}])

        async def run_tool(name, args):
            from core import tracing
            with tracing.span("tool_call", name) as span:
                env = (tool or (lambda a: {"ok": True, "tool": name, "data": {"id": a["report_id"]}}))(args)
                if not env["ok"]:
                    span.fail("tool_error", env["error"])
                return env
        monkeypatch.setattr(loop, "_run_tool", run_tool)
    return items, setup


def _records(items, kind):
    return [payload for k, payload in items if k == kind]


def _run(text, close_after=None):
    async def go():
        frames = []
        stream = loop.run_agent_stream(text, "s1", lambda event, data: (event, data),
                                       fast_lane=False, use_subagent=False)
        async for frame in stream:
            frames.append(frame)
            if close_after and len(frames) == close_after:
                await stream.aclose()
                break
        return frames
    return asyncio.run(go())


def test_a_run_records_its_span_tree_events_totals_and_tool_errors(recorded):
    items, setup = recorded
    setup([_tool_round(7), [_chunk("结论"), _chunk(usage={"prompt_tokens": 150,
                                                         "completion_tokens": 9,
                                                         "total_tokens": 159})]],
          tool=lambda a: {"ok": False, "tool": "read_report", "error": "研报不存在"})
    frames = _run("看看研报")

    [run] = _records(items, "run")
    assert run["input_text"] == "看看研报" and run["versions"] == {"commit": "abc"}
    spans = {row["span_id"]: row for row, _ in _records(items, "span")}
    kinds = sorted(row["kind"] for row in spans.values())
    assert kinds == ["llm_call", "llm_call", "round", "round", "route", "run", "tool_call"]
    tool = next(r for r in spans.values() if r["kind"] == "tool_call")
    assert tool["status"] == "error" and tool["attrs"]["error"] == "研报不存在"
    assert spans[tool["parent_id"]]["name"] == "round 1"
    for call in (r for r in spans.values() if r["kind"] == "llm_call"):
        assert spans[call["parent_id"]]["kind"] == "round"
        assert call["attrs"]["model"] and call["input_ref"]["messages"]

    events = _records(items, "event")
    assert [seq for _, seq, *_ in events] == list(range(1, len(events) + 1))
    assert [kind for _, _, kind, *_ in events] == [event for event, _ in frames] + ["run_finished", "done"]
    closing = json.loads(events[-2][3])
    assert (closing["status"], closing["outcome"], closing["rounds"], closing["tool_calls"]) == \
        ("completed", "answered", 2, 1)
    tool_event = next(json.loads(data) for _, _, kind, data, _ in events if kind == "tool_call")
    assert tool_event["error"] == "研报不存在" and tool_event["call_id"] == "call_7"

    [finish] = _records(items, "finish")
    assert (finish["status"], finish["outcome"], finish["path"]) == ("completed", "answered", "full")
    assert finish["final_text"] == "结论"
    assert (finish["rounds"], finish["llm_calls"], finish["tool_calls"], finish["tool_failures"]) == (2, 2, 1, 1)
    assert (finish["prompt_tokens"], finish["completion_tokens"]) == (250, 14)
    assert finish["first_delta_ms"] is not None


def test_a_client_that_stops_reading_leaves_the_run_cancelled(recorded):
    items, setup = recorded
    setup([_tool_round(7), [_chunk("结论")]])
    _run("看看研报", close_after=1)
    [finish] = _records(items, "finish")
    assert (finish["status"], finish["outcome"]) == ("cancelled", "client_closed")


def test_rounds_running_out_are_recorded_as_round_limit(recorded, monkeypatch):
    items, setup = recorded
    monkeypatch.setattr(loop, "MAX_ROUNDS", 1)
    monkeypatch.setattr(loop._decision_loop, "__defaults__", (1,))
    setup([_tool_round(7), [_chunk("只能先答到这里")]])
    _run("看看研报")
    [finish] = _records(items, "finish")
    assert (finish["status"], finish["outcome"]) == ("completed", "round_limit")
    assert finish["rounds"] == 2


def test_without_a_recorder_the_run_is_untraced_and_answers_normally(recorded, monkeypatch):
    items, setup = recorded
    monkeypatch.setattr(agent_runs, "new_recorder", lambda *a, **k: None)
    setup([[_chunk("直接回答")]])
    frames = _run("你好")
    assert ("delta", {"text": "直接回答"}) in frames and items == []


def test_recorder_totals_survive_a_failing_writer():
    writer = agent_runs._Writer.__new__(agent_runs._Writer)
    writer.dropped, writer._last_warning = 0, 0.0

    def broken(*args):
        raise RuntimeError("db down")
    writer.write = broken
    writer.flush_items([("run", {}), ("event", ("r", 1, "delta", "{}", "t"))])
    assert writer.dropped == 2


def test_a_managed_run_logs_the_loop_frames_between_run_started_and_done(recorded):
    from harness import runs
    items, setup = recorded
    setup([[_chunk("直接回答")]])

    async def go():
        manager = runs.RunManager(4)
        run = manager.start("你好", "s1", None, fast_lane=False)
        await run.task
        return run, [frame async for frame in manager.follow(run.run_id) if frame]
    run, frames = asyncio.run(go())
    kinds = [kind for _, kind, *_ in frames]
    assert kinds[0] == "run_started" and kinds[-2:] == ["run_finished", "done"]
    assert ("delta", {"text": "直接回答"}) in [(kind, data) for _, kind, data, _ in frames]
    [finish] = _records(items, "finish")
    assert (finish["run_id"], finish["status"], finish["final_text"]) == (run.run_id, "completed", "直接回答")
    assert [seq for _, seq, *_ in _records(items, "event")] == [seq for seq, *_ in frames]
