# -*- encoding: utf-8 -*-
"""Replay a frozen Agent run: the same question and history, its recorded tool results,
and optionally its recorded model outputs.

Three modes (docs/agents/agent_loop.md, section 9):
  full   model and tools both answer from the recording: zero tokens, deterministic;
         a regression test of the loop, sandbox counters and event protocol (pytest)
  tools  the model is called for real, tools answer from the recording looked up by
         (tool, normalized args): compares prompts, routing, models, thinking switches
  live   everything real: the existing run_agent_eval behaviour, for release checks

A call the recording does not have is, in tools mode, run for real and the case marked
partially live (strict=True turns it into a "no recording" tool error instead); in full
mode a model call past the recording raises ReplayDrift.

A golden case (evals/golden/*.json):
  {id, type, source, source_run_id, recorded_at, versions, question, history: [messages],
   expect: {tools_any, contains_any, must_cite, ...},
   recording: {tools: [{name, args, result}], llm: [{purpose, output, usage}], final_text}}
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from contextlib import ExitStack, contextmanager
from typing import Any, Dict, Iterator, List, Optional, Tuple

GOLDEN_VERSION = 1


class ReplayDrift(RuntimeError):
    """The code under test asked for more model calls than the recording holds."""


# ---------- freezing a recorded run into a case ----------

def _history(spans: List[Dict[str, Any]], question: str) -> List[Dict[str, Any]]:
    """The session history the run was given: the messages between the system prompt and
    the question in the first model call that carried the question."""
    for span in spans:
        messages = span.get("input") if span["kind"] == "llm_call" else None
        if not isinstance(messages, list) or not messages:
            continue
        for index in range(len(messages) - 1, 0, -1):
            message = messages[index] or {}
            if message.get("role") == "user" and message.get("content") == question:
                return [m for m in messages[1:index] if isinstance(m, dict)]
    return []


def _inside_tool(span: Dict[str, Any], by_id: Dict[str, Dict[str, Any]]) -> bool:
    """Whether a span ran inside a tool call (a tool that asks a model itself)."""
    parent = by_id.get(span.get("parent_id"))
    while parent is not None:
        if parent["kind"] == "tool_call":
            return True
        parent = by_id.get(parent.get("parent_id"))
    return False


def case_from_run(run: Dict[str, Any], case_id: str, case_type: str = "auto",
                  expect: Optional[Dict[str, Any]] = None, source: str = "manual") -> Dict[str, Any]:
    """A golden case from tools.agent_runs.run_payload(run_id).

    Only the Agent's own model calls are kept: a tool that asks a model inside itself is
    replayed from its recorded result, so its calls never happen in a replay."""
    spans = run["spans"]
    by_id = {span.get("span_id"): span for span in spans if span.get("span_id")}
    tools = [{"name": span["name"], "args": span.get("input") or {}, "result": span.get("output")}
             for span in spans if span["kind"] == "tool_call" and not _inside_tool(span, by_id)]
    llm = [{"purpose": span["name"], "output": span.get("output"),
            "usage": {k: (span.get("attrs") or {}).get(k)
                      for k in ("prompt_tokens", "completion_tokens", "cached_tokens")}}
           for span in spans if span["kind"] == "llm_call" and not _inside_tool(span, by_id)]
    return {
        "golden_version": GOLDEN_VERSION,
        "id": case_id, "type": case_type, "source": source,
        "source_run_id": run["run_id"], "recorded_at": str(run.get("created_at") or "")[:19],
        "versions": run.get("versions") or {},
        "question": run["input_text"],
        "history": _history(spans, run["input_text"]),
        "expect": expect or {},
        "recording": {"path": run.get("path"), "status": run.get("status"),
                      "tools": tools, "llm": llm, "final_text": run.get("final_text") or ""},
    }


# ---------- recorded tools ----------

def _norm(value: Any) -> Any:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return {k: _norm(v) for k, v in value.items() if v not in (None, "", [], {})}
    if isinstance(value, (list, tuple)):
        items = [_norm(v) for v in value]
        # a list of plain values is a set to the tools (stocks, metrics): order does not matter
        if all(isinstance(v, (str, int, float, bool)) for v in items):
            return sorted(items, key=lambda v: (type(v).__name__, str(v)))
        return items
    return value


def args_key(name: str, args: Any) -> str:
    """(tool, args) with empty values dropped, keys and plain lists sorted, strings trimmed."""
    return name + json.dumps(_norm(args if args is not None else {}), ensure_ascii=False,
                             sort_keys=True, default=str)


class RecordedTools:
    """Stands in for the tool registry's call(): recorded results by (tool, args).

    With `schemas` (tool name -> params_schema) both sides are keyed by what the tool
    really receives: parameters it does not declare dropped (the registry drops them too)
    and declared defaults filled in, so `mode` left out and `mode="single"` are one call."""

    def __init__(self, recorded: List[Dict[str, Any]], live=None, strict: bool = False,
                 schemas: Optional[Dict[str, Dict[str, Any]]] = None):
        self.schemas = schemas or {}
        self.results = {self.key(item["name"], item.get("args")): item.get("result") for item in recorded}
        self.live, self.strict = live, strict
        self.unrecorded: List[str] = []

    def key(self, name: str, args: Any) -> str:
        schema = (self.schemas.get(name) or {}).get("properties")
        if schema and isinstance(args, dict):
            effective = {k: v for k, v in args.items() if k in schema}
            for param, spec in schema.items():
                if effective.get(param) is None and isinstance(spec, dict) and "default" in spec:
                    effective[param] = spec["default"]
            args = effective
        return args_key(name, args)

    def __call__(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        key = self.key(name, args)
        result = self.results.get(key)
        if isinstance(result, dict) and "ok" in result:
            return result
        self.unrecorded.append(key[:200])
        if self.strict or self.live is None:
            return {"ok": False, "tool": name, "error": "无录制: 回放数据里没有这次调用 (工具+参数)"}
        return self.live(name, args)


# ---------- recorded model ----------

def _chunk(delta: Dict[str, Any], usage: Optional[Dict[str, Any]] = None, finish: Optional[str] = None):
    from openai.types.chat import ChatCompletionChunk
    return ChatCompletionChunk.model_validate({
        "id": "replay", "object": "chat.completion.chunk", "created": 0, "model": "replay",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}] if delta is not None else [],
        "usage": usage})


def _usage(recorded: Dict[str, Any]) -> Dict[str, Any]:
    prompt = int(recorded.get("prompt_tokens") or 0)
    completion = int(recorded.get("completion_tokens") or 0)
    return {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion}


def _calls(output: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Tool calls of a recorded output, streamed ({id, name, arguments}) or not ({id, function})."""
    calls = []
    for call in output.get("tool_calls") or ():
        function = call.get("function") or {}
        calls.append({"id": call.get("id") or f"call_{len(calls)}",
                      "name": call.get("name") or function.get("name") or "",
                      "arguments": call.get("arguments") or function.get("arguments") or "{}"})
    return calls


class RecordedModel:
    """A stand-in OpenAI client: each create() returns the next recorded model output."""

    def __init__(self, recorded: List[Dict[str, Any]]):
        self.outputs = list(recorded)
        self.used = 0
        self.chat = self
        self.completions = self

    def with_options(self, **_: Any) -> "RecordedModel":
        return self

    def create(self, model: str = "", stream: bool = False, **_: Any):
        if self.used >= len(self.outputs):
            raise ReplayDrift(f"录制里只有 {len(self.outputs)} 次模型调用, 当前代码要第 {self.used + 1} 次")
        item = self.outputs[self.used]
        self.used += 1
        output = item.get("output") or {}
        if not isinstance(output, dict):
            output = {"content": str(output)}
        content, calls, usage = output.get("content") or "", _calls(output), _usage(item.get("usage") or {})
        if stream:
            chunks = []
            if content:
                chunks.append(_chunk({"content": content}))
            for index, call in enumerate(calls):
                chunks.append(_chunk({"tool_calls": [{"index": index, "id": call["id"], "type": "function",
                                                      "function": {"name": call["name"],
                                                                   "arguments": call["arguments"]}}]}))
            chunks.append(_chunk({}, finish="tool_calls" if calls else "stop"))
            chunks.append(_chunk(None, usage=usage))
            return iter(chunks)
        from openai.types.chat import ChatCompletion
        return ChatCompletion.model_validate({
            "id": "replay", "object": "chat.completion", "created": 0, "model": "replay",
            "choices": [{"index": 0, "finish_reason": "tool_calls" if calls else "stop",
                         "message": {"role": "assistant", "content": content or None,
                                     "tool_calls": [{"id": c["id"], "type": "function",
                                                     "function": {"name": c["name"], "arguments": c["arguments"]}}
                                                    for c in calls] or None}}],
            "usage": usage})


# ---------- running a case ----------

@contextmanager
def _patched(obj: Any, name: str, value: Any) -> Iterator[None]:
    old = getattr(obj, name)
    setattr(obj, name, value)
    try:
        yield
    finally:
        setattr(obj, name, old)


def run_case(case: Dict[str, Any], mode: str = "tools", strict: bool = False,
             tags: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Answer one golden case; returns what scoring needs (answer, tools, outputs, totals)."""
    from core import llm as llm_module
    from harness import loop, run_trace, session, trajectory
    from harness.mcp import get_registry
    import tools.agent_runs as agent_runs

    recording = case.get("recording") or {}
    registry = get_registry()
    live_call = registry.call
    schemas = {name: spec.params_schema for name, spec in (getattr(registry, "_tools", None) or {}).items()}
    recorded_tools = RecordedTools(recording.get("tools") or [], live=live_call, strict=strict, schemas=schemas)
    source = recorded_tools if mode in ("full", "tools") else live_call
    tool_outputs: List[Any] = []

    def call(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        result = source(name, args)
        tool_outputs.append(result)       # what the model was given, recorded or live
        return result
    session_id = f"eval-{case['id']}-{uuid.uuid4().hex[:6]}"
    history = list(case.get("history") or [])
    text = case["question"]

    # The run is stored with its batch when the run store is up; otherwise kept here only.
    local: List[Tuple[str, Any]] = []
    recorder = agent_runs.new_recorder(session_id, text, None, run_trace.versions(), tags=tags) \
        or agent_runs.RunRecorder(local.append, session_id, text, None, {}, tags=tags)
    trace = run_trace.RunTrace(recorder, text)
    frames: List[Tuple[str, Any]] = []
    t0 = time.perf_counter()

    async def go():
        async for frame in loop.run_agent_stream(text, session_id, lambda e, d: (e, d),
                                                 fast_lane=False, trace=trace):
            frames.append(frame)

    with ExitStack() as stack:
        stack.enter_context(_patched(session, "get_messages", lambda sid, *a, **k: list(history)))
        # Evaluation runs live in agent.run with their batch, not among the users' trajectories.
        stack.enter_context(_patched(trajectory, "open_turn", lambda *a, **k: (lambda *b: None)))
        stack.enter_context(_patched(registry, "call", call))
        if mode == "full":
            model = RecordedModel(recording.get("llm") or [])
            stack.enter_context(_patched(llm_module, "OpenAI", lambda *a, **k: model))
        error = None
        try:
            asyncio.run(go())
        except ReplayDrift as drift:
            error = str(drift)
    totals = dict(recorder.totals)
    answer, tools_called, failures = "", [], 0
    for kind, data in frames:
        if kind == "delta":
            answer = data["text"] if data.get("replace") else answer + data["text"]
        elif kind == "tool_call":
            tools_called.append(data.get("tool"))
            failures += not data.get("ok", True)
        elif kind == "error" and not error:
            error = data.get("message")
    # The answer is the final round's text (what the run stores and a follow-up sees); the
    # streamed frames also carry narration a client is told to replace.
    final_text = getattr(trace, "final_text", None)
    return {
        "id": case["id"], "run_id": trace.run_id, "mode": mode,
        "answer": final_text if final_text is not None else answer, "streamed": answer,
        "tools_called": tools_called, "tool_outputs": tool_outputs, "error": error,
        "drift": bool(error and "录制里只有" in error),
        "unrecorded": recorded_tools.unrecorded,
        "partial_live": mode == "tools" and not strict and bool(recorded_tools.unrecorded),
        "efficiency": {**totals, "tool_failures": failures,
                       "total_ms": int((time.perf_counter() - t0) * 1000)},
    }

