"""Agent run records: the recorder a run writes through, and the background writer behind it.

A run's events and spans go into an in-memory queue; one daemon thread flushes the
queue to PG in batches (storage.repositories.agent_runs). The answer path never
waits on the database: a full queue drops the newest records, a failed flush drops
its batch, and both are logged. With `agent.runs.enabled: false`, or when the schema
could not be prepared at startup, new_recorder() returns None and runs go untraced.
"""
from __future__ import annotations

import queue
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from core.config import get_config
from core.logger import get_logger
from core.tracing import encode

logger = get_logger(__name__)

_QUEUE_MAX = 20_000
_FLUSH_SECONDS = 0.5
_BATCH_MAX = 500


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class _Writer:
    """Single background thread draining queued records into one transaction per batch."""

    def __init__(self, write: Callable[..., None]):
        self.write = write
        self.queue: "queue.Queue[tuple]" = queue.Queue(maxsize=_QUEUE_MAX)
        self.dropped = 0
        self._last_warning = 0.0
        self._thread = threading.Thread(target=self._loop, name="agent-run-writer", daemon=True)
        self._thread.start()

    def put(self, item: tuple) -> None:
        try:
            self.queue.put_nowait(item)
        except queue.Full:
            self.dropped += 1
            self._warn(f"Agent 运行记录队列已满，丢弃 {self.dropped} 条")

    def _warn(self, message: str) -> None:
        if time.time() - self._last_warning > 60:
            self._last_warning = time.time()
            logger.warning(message)

    def _drain(self, first: tuple) -> List[tuple]:
        items = [first]
        while len(items) < _BATCH_MAX:
            try:
                items.append(self.queue.get_nowait())
            except queue.Empty:
                break
        return items

    def flush_items(self, items: List[tuple]) -> None:
        runs, events, spans, finishes, sessions, blobs = [], [], [], [], {}, {}
        for kind, payload in items:
            if kind == "run":
                runs.append(payload)
            elif kind == "event":
                events.append(payload)
            elif kind == "span":
                row, span_blobs = payload
                spans.append(row)
                blobs.update(span_blobs)
            elif kind == "finish":
                finishes.append(payload)
            elif kind == "session":
                sessions[payload["session_id"]] = payload    # the latest write of a session wins
        try:
            self.write(runs, events, spans, blobs, finishes, list(sessions.values()))
        except Exception as error:  # noqa: BLE001 lose traces, never answers
            self.dropped += len(items)
            self._warn(f"Agent 运行记录写入失败，本批 {len(items)} 条丢弃: {type(error).__name__}: {error}")

    def _loop(self) -> None:
        while True:
            first = self.queue.get()
            time.sleep(_FLUSH_SECONDS)     # let a burst of deltas and spans share one transaction
            items = self._drain(first)
            try:
                self.flush_items(items)
            finally:
                for _ in items:
                    self.queue.task_done()

    def idle(self, timeout: float) -> bool:
        """Wait until every queued record has been written (or dropped)."""
        deadline = time.time() + timeout
        while self.queue.unfinished_tasks and time.time() < deadline:
            time.sleep(0.05)
        return not self.queue.unfinished_tasks


_writer: Optional[_Writer] = None
_writer_lock = threading.Lock()
_ready = False


def _get_writer() -> _Writer:
    global _writer
    with _writer_lock:
        if _writer is None:
            from storage.repositories.agent_runs import write_batch
            _writer = _Writer(write_batch)
        return _writer


def prepare_run_store() -> None:
    """At startup: create the agent schema, close runs a previous process left open,
    drop payloads past retention. Recording stays off if any of it fails."""
    global _ready
    if not get_config().get("agent.runs.enabled", True):
        logger.info("Agent 运行记录已关闭 (agent.runs.enabled=false)")
        return
    from storage.repositories.agent_runs import mark_interrupted, purge_blobs
    from storage.schema.agent import ensure_agent_schema
    ensure_agent_schema()
    closed = mark_interrupted()
    if closed:
        logger.warning("上次进程退出时仍有 %s 个 Agent 运行未结束，已标为 interrupted", closed)
    days = int(get_config().get("agent.runs.blob_retention_days", 90) or 0)
    if days > 0:
        purge_blobs(days)
    _ready = True


def flush_run_store(timeout: float = 5.0) -> bool:
    """Write out what is queued; call before the process exits (shutdown, CLI)."""
    return _writer.idle(timeout) if _writer is not None else True


def latest_runs(limit: int = 20) -> List[Dict[str, Any]]:
    from storage.repositories.agent_runs import runs_overview
    return runs_overview(limit)


def run_spans(run_id: str) -> List[Dict[str, Any]]:
    from storage.repositories.agent_runs import spans_of_run
    return spans_of_run(run_id)


def store_ready() -> bool:
    """Whether runs and sessions are being stored (schema prepared, recording on)."""
    return _ready and bool(get_config().get("agent.runs.enabled", True))


def session_turns(session_id: str, limit: int = 12) -> List[Dict[str, Any]]:
    """A session's last finished questions and answers with their tool digests, oldest first."""
    from storage.repositories.agent_runs import session_turns as turns
    return turns(session_id, limit)


def load_session_stocks(session_id: str) -> Optional[List[Any]]:
    """A session's stored stock slots, None if it has none."""
    from storage.repositories.agent_runs import session_stocks
    return session_stocks(session_id)


def save_session_stocks(session_id: str, caller_scope: Optional[str], stocks: List[Any]) -> None:
    """Queue a session's stock slots for the background writer; never blocks, never raises."""
    if not store_ready():
        return
    try:
        _get_writer().put(("session", {"session_id": session_id, "caller_scope": caller_scope,
                                       "stock_slots": [list(item) for item in stocks],
                                       "updated_at": _now()}))
    except Exception as error:  # noqa: BLE001
        logger.warning("会话股票槽位写入排队失败: %s", error)


def recent_runs(caller_scope: Optional[str], limit: int = 5, keyword: str = "") -> List[Dict[str, Any]]:
    """Finished runs, newest first, limited to the caller's own (all of them for a local CLI)."""
    from storage.repositories.agent_runs import recent_runs as recent
    return recent(caller_scope, limit, keyword)


def run_payload(run_id: str) -> Optional[Dict[str, Any]]:
    """A stored run with its spans' inputs and outputs (for freezing evaluation cases)."""
    from storage.repositories.agent_runs import run_with_payloads
    return run_with_payloads(run_id)


def user_questions(limit: int = 36) -> List[Dict[str, Any]]:
    """Newest answered web questions, for re-recording real questions as golden cases."""
    from storage.repositories.agent_runs import user_questions as questions
    return questions(limit)


def run_head(run_id: str) -> Optional[Dict[str, Any]]:
    """Who owns a stored run and whether it is still open; None if there is no such run."""
    from storage.repositories.agent_runs import run_head as head
    return head(run_id)


def run_events(run_id: str, after: int = 0) -> List[Dict[str, Any]]:
    """A stored run's frames after `after`, in order: what a late subscriber replays."""
    from storage.repositories.agent_runs import events_after
    return events_after(run_id, after)


def session_runs(session_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    """A session's runs, oldest first: what a reloaded page rebuilds its conversation from."""
    from storage.repositories.agent_runs import runs_of_session
    return runs_of_session(session_id, limit)


class RunRecorder:
    """Everything one run writes: its row, its events in order, its spans, its totals."""

    def __init__(self, sink: Callable[[tuple], None], session_id: Optional[str], text: str,
                 caller_scope: Optional[str] = None, versions: Optional[Dict[str, Any]] = None,
                 run_id: Optional[str] = None, tags: Optional[Dict[str, Any]] = None):
        """`tags`: eval_batch_id / replay_of for runs an evaluation makes."""
        self.sink = sink
        self.run_id = run_id or str(uuid.uuid4())
        self._lock = threading.Lock()
        self._seq = 0
        self._t0 = time.perf_counter()
        self.first_delta_ms: Optional[int] = None
        self.totals = {"rounds": 0, "llm_calls": 0, "tool_calls": 0, "tool_failures": 0,
                       "prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0}
        self._finished = False
        sink(("run", {"run_id": self.run_id, "session_id": session_id, "caller_scope": caller_scope,
                      "input_text": text, "versions": versions or {}, "created_at": _now(),
                      **{k: v for k, v in (tags or {}).items() if k in ("eval_batch_id", "replay_of")}}))

    def event(self, kind: str, data: Any, seq: Optional[int] = None) -> None:
        """One SSE frame, in the order the client receives them; `seq` is the run's own
        frame number when the caller keeps one (harness.run_trace does)."""
        with self._lock:
            if self._finished:
                return
            self._seq = seq if seq is not None else self._seq + 1
            seq = self._seq
            if kind == "delta" and self.first_delta_ms is None:
                self.first_delta_ms = int((time.perf_counter() - self._t0) * 1000)
        try:
            self.sink(("event", (self.run_id, seq, kind[:24], encode(data), _now())))
        except Exception:  # noqa: BLE001
            pass

    def span_finished(self, row: Dict[str, Any], blobs: Dict[str, str]) -> None:
        attrs = row.get("attrs") or {}
        with self._lock:
            if row["kind"] == "round":
                self.totals["rounds"] += 1
            elif row["kind"] == "llm_call":
                self.totals["llm_calls"] += 1
                for key in ("prompt_tokens", "completion_tokens", "cached_tokens"):
                    self.totals[key] += int(attrs.get(key) or 0)
            elif row["kind"] == "tool_call":
                self.totals["tool_calls"] += 1
                self.totals["tool_failures"] += row["status"] != "ok"
        self.sink(("span", (row, dict(blobs))))

    def finish(self, status: str, outcome: Optional[str], final_text: str = "",
               path: Optional[str] = None, domain: Optional[str] = None, escalated: bool = False,
               error: Optional[str] = None, tools: Optional[List[Dict[str, Any]]] = None) -> None:
        with self._lock:
            if self._finished:
                return
            self._finished = True
            totals = dict(self.totals)
        self.sink(("finish", {
            "run_id": self.run_id, "status": status, "outcome": outcome, "path": path,
            "domain": domain, "escalated": bool(escalated), "final_text": final_text or None,
            "tools": tools or None,
            **totals, "first_delta_ms": self.first_delta_ms,
            "total_ms": int((time.perf_counter() - self._t0) * 1000),
            "error": (error or None) and str(error)[:1000], "finished_at": _now()}))


def new_recorder(session_id: Optional[str], text: str, caller_scope: Optional[str] = None,
                 versions: Optional[Dict[str, Any]] = None,
                 run_id: Optional[str] = None,
                 tags: Optional[Dict[str, Any]] = None) -> Optional[RunRecorder]:
    """A recorder for one run, or None when recording is off or the store is not ready."""
    if not _ready or not get_config().get("agent.runs.enabled", True):
        return None
    try:
        return RunRecorder(_get_writer().put, session_id, text, caller_scope, versions, run_id, tags)
    except Exception as error:  # noqa: BLE001
        logger.warning("Agent 运行记录不可用 (本轮不记录): %s", error)
        return None
