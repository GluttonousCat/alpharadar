"""Agent runs that outlive the connection that asked for them.

A question becomes a run: RunManager starts it as an asyncio task in this process and
hands back its run_id at once. The HTTP side only subscribes. Closing the page or losing
the network ends a subscription, never the run; only cancel() (the stop button) or the
process exiting does.

Every frame a run emits is numbered by its RunTrace (seq, from 1), kept in memory here
for subscribers, and written to agent.run_event by the recorder. A subscriber replays
the frames after the seq it already has, then follows live ones; once a run has left
memory (finished a while ago, or before a restart) its frames are read back from PG.

Limits: at most `agent.runs.max_concurrent` (default 4) runs execute at once, the rest
wait their turn; one session has at most one run in progress (SessionBusy otherwise),
so two questions never interleave the same history. A tool already running in a thread
cannot be stopped: a cancelled run drops its result.
"""
from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

from core.config import get_config
from core.logger import get_logger
from harness import run_trace

logger = get_logger(__name__)

HEARTBEAT_SECONDS = 15.0       # a comment frame on an idle subscription keeps proxies from closing it
KEEP_FINISHED_SECONDS = 600.0  # finished runs answer from memory this long, then from PG

Frame = Tuple[int, str, Any, float]   # (seq, kind, data, unix ts)


class SessionBusy(Exception):
    """The session already has a run in progress."""

    def __init__(self, run_id: str):
        super().__init__(run_id)
        self.run_id = run_id


class RunNotFound(Exception):
    """No such run, or not one this caller may see."""


@dataclass
class ActiveRun:
    run_id: str
    session_id: Optional[str]
    scope: Optional[str]
    loop: asyncio.AbstractEventLoop
    trace: Any = None
    task: Optional[asyncio.Task] = None
    frames: List[Frame] = field(default_factory=list)
    finished: bool = False
    _changed: asyncio.Event = field(default_factory=asyncio.Event)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def publish(self, seq: int, kind: str, data: Any) -> None:
        """Frame listener on the run's context: called in seq order, possibly from a worker thread."""
        with self._lock:
            self.frames.append((seq, kind, data, time.time()))
        self._wake()

    def _wake(self) -> None:
        try:
            self.loop.call_soon_threadsafe(self._notify)
        except RuntimeError:   # loop closed (process exiting)
            pass

    def _notify(self) -> None:
        changed, self._changed = self._changed, asyncio.Event()
        changed.set()

    def after(self, seq: int) -> List[Frame]:
        with self._lock:
            # seq starts at 1 and has no gaps, so frame n sits at index n - 1
            return self.frames[seq:] if seq >= 0 else list(self.frames)


def _no_sse(event: str, data: Any) -> None:
    """The run's frames reach subscribers through its trace, not through the generator."""
    return None


class RunManager:
    def __init__(self, max_concurrent: Optional[int] = None):
        limit = max_concurrent or int(get_config().get("agent.runs.max_concurrent", 4) or 4)
        self.max_concurrent = max(1, limit)
        self.loop = asyncio.get_running_loop()
        self._slots = asyncio.Semaphore(self.max_concurrent)
        self._running = 0
        self._runs: Dict[str, ActiveRun] = {}
        self._by_session: Dict[str, str] = {}

    # ---------- starting and stopping ----------
    def start(self, text: str, session_id: Optional[str], caller: Any = None,
              fast_lane: Optional[bool] = None) -> ActiveRun:
        """Open a run and start it in the background; returns before it does any work."""
        if session_id and session_id in self._by_session:
            raise SessionBusy(self._by_session[session_id])
        from harness.caller import as_caller
        with as_caller(caller):
            trace = run_trace.open_run(session_id, text)
            run = ActiveRun(trace.run_id, session_id, getattr(caller, "scope", None), self.loop, trace)
            trace.ctx.on("frame", run.publish)     # released with the run; several subscribers may listen
            self._runs[run.run_id] = run
            if session_id:
                self._by_session[session_id] = run.run_id
            trace.event("run_started", {"run_id": run.run_id})
            # create_task copies this context: the run's tools still see who asked.
            run.task = self.loop.create_task(self._drive(run, text, session_id, fast_lane),
                                             name=f"agent-run-{run.run_id[:8]}")
        return run

    async def _drive(self, run: ActiveRun, text: str, session_id: Optional[str],
                     fast_lane: Optional[bool]) -> None:
        trace = run.trace
        try:
            if self._running >= self.max_concurrent:
                trace.event("stage", {"stage": "queue",
                                      "message": f"排队中：已有 {self.max_concurrent} 个回答在生成"})
            async with self._slots:
                self._running += 1
                try:
                    from harness import loop as agent_loop
                    async for _ in agent_loop.run_agent_stream(text, session_id, _no_sse,
                                                               fast_lane=fast_lane, trace=trace):
                        pass
                finally:
                    self._running -= 1
        except asyncio.CancelledError:
            # Cancelled before the loop started (still queued); inside it the loop records it.
            trace.finish(trace.cancel_status, trace.cancel_outcome)
        except Exception as error:  # noqa: BLE001 the loop reports its own errors; this is a last resort
            logger.error("Agent 运行异常: %s", error, exc_info=True)
            trace.event("error", {"message": f"Agent 执行失败: {error}"})
            trace.finish("failed", "error", error=f"{type(error).__name__}: {error}")
        finally:
            if not trace.finished:   # a stand-in loop (tests) that never finished its trace
                trace.finish("completed", "answered")
            run.finished = True
            if session_id and self._by_session.get(session_id) == run.run_id:
                del self._by_session[session_id]
            run._notify()
            self.loop.call_later(KEEP_FINISHED_SECONDS, self._runs.pop, run.run_id, None)

    def cancel(self, run_id: str, scope: Optional[str], status: str = "cancelled",
               outcome: str = "user_cancelled", notice: Optional[str] = None) -> bool:
        """Stop a run; False when it already ended. RunNotFound when it is not this caller's."""
        run = self._runs.get(run_id)
        if run is None or run.scope != scope:
            raise RunNotFound(run_id)
        if run.finished or run.task is None or run.task.done():
            return False
        run.trace.cancel_status, run.trace.cancel_outcome = status, outcome
        if notice:
            run.trace.event("error", {"message": notice})
        run.task.cancel()
        return True

    async def shutdown(self, timeout: float = 5.0) -> None:
        """Process exit: close every open run as interrupted, so none is left 'running'."""
        tasks = []
        for run in list(self._runs.values()):
            if run.task is not None and not run.task.done():
                self.cancel(run.run_id, run.scope, "interrupted", "server_restart",
                            "服务重启，回答中断，可重试")
                tasks.append(run.task)
        if tasks:
            await asyncio.wait(tasks, timeout=timeout)

    def active(self, run_id: str) -> Optional[ActiveRun]:
        return self._runs.get(run_id)

    def session_run(self, session_id: str) -> Optional[str]:
        """The run in progress for a session, if any."""
        return self._by_session.get(session_id)

    # ---------- following a run ----------
    async def check(self, run_id: str, scope: Optional[str]) -> None:
        """RunNotFound unless the run exists and belongs to this caller."""
        run = self._runs.get(run_id)
        if run is not None:
            if run.scope != scope:
                raise RunNotFound(run_id)
            return
        from tools.agent_runs import run_head
        try:
            head = await asyncio.to_thread(run_head, run_id)
        except Exception as error:  # noqa: BLE001 store down or not ready
            logger.warning("读取 Agent 运行记录失败: %s", error)
            head = None
        if not head or head.get("caller_scope") != scope:
            raise RunNotFound(run_id)

    async def follow(self, run_id: str, after: int = 0) -> AsyncIterator[Optional[Frame]]:
        """Frames with seq > after, then live ones until the run's last frame.
        Yields None when nothing happened for HEARTBEAT_SECONDS. Call check() first."""
        run = self._runs.get(run_id)
        if run is None:
            from tools.agent_runs import run_events
            rows = await asyncio.to_thread(run_events, run_id, after)
            for row in rows:
                yield int(row["seq"]), row["type"], row["data"], float(row["ts"] or 0)
            return
        while True:
            changed = run._changed
            for frame in run.after(after):
                after = frame[0]
                yield frame
            if run.finished and not run.after(after):
                return
            try:
                await asyncio.wait_for(changed.wait(), HEARTBEAT_SECONDS)
            except asyncio.TimeoutError:
                yield None

    async def session(self, session_id: str) -> List[Dict[str, Any]]:
        """A session's runs (stored ones, plus one still too new to be stored)."""
        from tools.agent_runs import session_runs
        try:
            rows = await asyncio.to_thread(session_runs, session_id)
        except Exception as error:  # noqa: BLE001
            logger.warning("读取 Agent 会话失败: %s", error)
            rows = []
        stored = {row["run_id"] for row in rows}
        for run in self._runs.values():
            if run.session_id == session_id and run.run_id not in stored:
                rows.append({"run_id": run.run_id, "status": "completed" if run.finished else "running"})
        live = self._by_session.get(session_id)
        for row in rows:
            if row["run_id"] == live:
                row["status"] = "running"
        return rows


_manager: Optional[RunManager] = None


def get_manager() -> RunManager:
    """The process's manager, bound to the running event loop."""
    global _manager
    loop = asyncio.get_running_loop()
    if _manager is None or _manager.loop is not loop:
        _manager = RunManager()
    return _manager


async def shutdown_runs(timeout: float = 5.0) -> None:
    if _manager is not None and _manager.loop is asyncio.get_running_loop():
        await _manager.shutdown(timeout)
