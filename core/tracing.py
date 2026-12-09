"""Span tree of one Agent run: who called what, with which input, how long, and how it ended.

A run opens a root span with a recorder (tools.agent_runs persists it); every span
below it reaches that recorder through its parent. Code that is not inside a run
gets NULL, whose methods do nothing, so instrumented infrastructure (core.llm, the
tool sandbox) costs nothing in offline jobs.

Parent lookup:
- `span(...)` sets the current span in a contextvar for the code inside the block;
  use it in plain synchronous code and inside asyncio tasks.
- An async generator must not keep a contextvar set across a `yield` (the consumer
  may resume it from another context). It passes its span explicitly and wraps only
  thread work in `within(span, fn)`, or sets it with `activate(span)` around an
  `await` that contains no `yield` (gather and create_task copy the context then).

Recording never raises: a failing recorder loses traces, never an answer.
"""
from __future__ import annotations

import hashlib
import json
import math
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterator, List, Optional, Protocol, Tuple

MAX_BLOB_CHARS = 200_000     # one stored input or output; longer ones keep their head and say so


class Recorder(Protocol):
    def span_finished(self, row: Dict[str, Any], blobs: Dict[str, str]) -> None: ...


def _clean(value: Any, depth: int = 0) -> Any:
    """JSON-safe copy: NaN/inf become null (jsonb rejects them), unknown objects become text."""
    if depth > 40:
        return str(value)
    if value is None or isinstance(value, (bool, int, str)):
        return value.replace("\x00", "") if isinstance(value, str) else value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): _clean(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_clean(v, depth + 1) for v in value]
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        try:
            return _clean(dump(exclude_none=True), depth + 1)
        except Exception:  # noqa: BLE001
            pass
    return str(value).replace("\x00", "")


def encode(value: Any) -> str:
    """Canonical JSON text of a value, secrets scrubbed, at most MAX_BLOB_CHARS."""
    from core.observability import scrub
    text = scrub(json.dumps(_clean(value), ensure_ascii=False, sort_keys=True))
    if len(text) > MAX_BLOB_CHARS:
        text = json.dumps({"truncated": True, "chars": len(text),
                           "head": text[:MAX_BLOB_CHARS]}, ensure_ascii=False)
    return text


def blob(value: Any) -> Tuple[str, str]:
    """(sha256, JSON text) of a value; equal content gets one stored copy."""
    text = encode(value)
    return hashlib.sha256(text.encode("utf-8")).hexdigest(), text


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Span:
    """One timed step. Finish it with end(); end() is idempotent."""

    def __init__(self, recorder: Recorder, run_id: str, kind: str, name: str,
                 parent_id: Optional[str] = None, round_no: Optional[int] = None,
                 **attrs: Any):
        self.recorder = recorder
        self.run_id = run_id
        self.id = str(uuid.uuid4())
        self.kind = kind
        self.name = name
        self.parent_id = parent_id
        self.round_no = round_no
        self.attrs: Dict[str, Any] = dict(attrs)
        self.status = "ok"
        self.started_at = _now()
        self._t0 = time.perf_counter()
        self._blobs: Dict[str, str] = {}
        self._refs: Dict[str, Any] = {}
        self._ended = False

    def __bool__(self) -> bool:
        return True

    def child(self, kind: str, name: str, round_no: Optional[int] = None, **attrs: Any) -> "Span":
        return Span(self.recorder, self.run_id, kind, name, self.id,
                    self.round_no if round_no is None else round_no, **attrs)

    def set(self, **attrs: Any) -> None:
        self.attrs.update(attrs)

    def _keep(self, value: Any) -> Optional[str]:
        try:
            sha, text = blob(value)
        except Exception:  # noqa: BLE001
            return None
        self._blobs[sha] = text
        return sha

    def input(self, value: Any) -> None:
        self._refs["input"] = self._keep(value)

    def input_messages(self, messages: List[Any]) -> None:
        """A model call's messages, one stored copy per message: later rounds resend
        the same history, so a run stores each message once instead of once per round."""
        self._refs["input"] = {"messages": [self._keep(m) for m in messages]}

    def output(self, value: Any) -> None:
        self._refs["output"] = self._keep(value)

    def fail(self, error: Any, message: Optional[str] = None) -> None:
        self.status = "error"
        if isinstance(error, BaseException):
            self.attrs["error_type"] = type(error).__name__
            message = message or str(error)
        else:
            self.attrs["error_type"] = str(error)
        if message:
            self.attrs["error"] = str(message)[:500]

    @property
    def elapsed_ms(self) -> int:
        return int((time.perf_counter() - self._t0) * 1000)

    def end(self, **attrs: Any) -> None:
        if self._ended:
            return
        self._ended = True
        self.attrs.update(attrs)
        try:
            from core.observability import scrub
            row = {
                "span_id": self.id, "run_id": self.run_id, "parent_id": self.parent_id,
                "kind": self.kind, "name": self.name[:200], "round_no": self.round_no,
                "status": self.status, "started_at": self.started_at, "ended_at": _now(),
                "duration_ms": self.elapsed_ms,
                "attrs": json.loads(scrub(json.dumps(_clean(self.attrs), ensure_ascii=False))),
                "input_ref": self._refs.get("input"), "output_ref": self._refs.get("output"),
            }
            self.recorder.span_finished(row, self._blobs)
        except Exception:  # noqa: BLE001 tracing must never break the traced work
            pass


class _NullSpan:
    """Stand-in outside a run: accepts every call and records nothing."""

    id = None
    run_id = None
    kind = name = ""
    round_no = None
    attrs: Dict[str, Any] = {}
    elapsed_ms = 0

    def __bool__(self) -> bool:
        return False

    def child(self, *args: Any, **kwargs: Any) -> "_NullSpan":
        return self

    def set(self, **attrs: Any) -> None:
        pass

    def input(self, value: Any) -> None:
        pass

    def input_messages(self, messages: List[Any]) -> None:
        pass

    def output(self, value: Any) -> None:
        pass

    def fail(self, error: Any, message: Optional[str] = None) -> None:
        pass

    def end(self, **attrs: Any) -> None:
        pass


NULL = _NullSpan()
_current: ContextVar[Any] = ContextVar("trace_span", default=NULL)


def current() -> Any:
    return _current.get()


def root(recorder: Optional[Recorder], run_id: str, name: str, **attrs: Any) -> Any:
    """The run's own span; NULL without a recorder."""
    if recorder is None:
        return NULL
    return Span(recorder, run_id, "run", name, **attrs)


def start(kind: str, name: str, parent: Any = None, **attrs: Any) -> Any:
    """A child of `parent` (default: the current span), not made current; end() it yourself."""
    parent = parent if parent is not None else current()
    return parent.child(kind, name, **attrs) if parent else NULL


@contextmanager
def activate(span: Any) -> Iterator[Any]:
    """Make `span` current for the block; keep the block free of `yield` in async generators."""
    token = _current.set(span)
    try:
        yield span
    finally:
        _current.reset(token)


def within(span: Any, fn: Callable[..., Any]) -> Callable[..., Any]:
    """`fn` run with `span` current: hand this to asyncio.to_thread from an async generator."""
    def run(*args: Any, **kwargs: Any) -> Any:
        with activate(span):
            return fn(*args, **kwargs)
    return run


def traced(kind: str, name: str, parent: Any, fn: Callable[..., Any]) -> Callable[..., Any]:
    """`fn` as its own span under `parent`, opened when it starts and closed when it returns
    or raises: hand this to asyncio.to_thread from an async generator."""
    def run(*args: Any, **kwargs: Any) -> Any:
        with span(kind, name, parent):
            return fn(*args, **kwargs)
    return run


@contextmanager
def span(kind: str, name: str, parent: Any = None, **attrs: Any) -> Iterator[Any]:
    """A current child span for the block; an exception marks it failed and propagates."""
    sp = start(kind, name, parent, **attrs)
    token = _current.set(sp)
    try:
        yield sp
    except BaseException as error:
        sp.fail(error)
        raise
    finally:
        _current.reset(token)
        sp.end()
