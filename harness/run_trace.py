"""One Agent run's record: its root span, its event log and how it ended (persisted by tools.agent_runs).

run_agent_stream opens a RunTrace per question (or takes the one harness.runs opened),
tees every SSE frame into it, hands its root span to the paths below, and finishes it
exactly once with a status and an outcome. The trace numbers the frames (seq, from 1)
and raises each on the run's context (harness/ctx.py): that is how a run's subscribers
and its trajectory file see them live. finish() closes the log with run_finished and done,
then raises run/finish and releases the context, so every run ends the same way and
leaves no subscriber behind. Without a recorder (recording off, store not ready) nothing
is persisted and the root span is core.tracing.NULL, but seq and the context still work.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import threading
import time
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

from core import tracing
from core.config import get_config
from core.logger import get_logger
from harness import ctx, observers

logger = get_logger(__name__)


@lru_cache(maxsize=1)
def _git_commit() -> Optional[str]:
    """HEAD commit of the working copy the service runs from, read without a subprocess."""
    try:
        git = Path(get_config().root_dir) / ".git"
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return head[:40]
        ref = head[5:]
        loose = git / ref
        if loose.exists():
            return loose.read_text(encoding="utf-8").strip()[:40]
        for line in (git / "packed-refs").read_text(encoding="utf-8").splitlines():
            if line.endswith(" " + ref):
                return line.split(" ", 1)[0][:40]
    except OSError:
        pass
    return None


def _digest(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def versions() -> Dict[str, Any]:
    """What this run was made of, so two evaluation runs can say what changed between them.
    The prompt digest covers the prompt's source, not its text, which carries today's date."""
    from harness import prompts
    from harness.subagent import DOMAIN_DEFS
    cfg = get_config()
    return {
        "commit": _git_commit(),
        "system_prompt": _digest(inspect.getsource(prompts.build_system_prompt)),
        "domains": _digest(DOMAIN_DEFS),
        "sandbox": _digest(cfg.get("agent.sandbox") or {}),
        "agent_model": cfg.get("llm.models.agent.model"),
        "agent_thinking": cfg.get("llm.models.agent.enable_thinking", cfg.get("llm.enable_thinking", True)),
    }


class RunTrace:
    def __init__(self, recorder: Any, text: str, run_id: Optional[str] = None,
                 session_id: Optional[str] = None):
        self.recorder = recorder
        self.run_id: str = recorder.run_id if recorder else (run_id or str(uuid.uuid4()))
        self.session_id = session_id
        self.root = tracing.root(recorder, recorder.run_id, "agent_run") if recorder else tracing.NULL
        self.root.input({"text": text})
        # The run's registration scope: whatever listens here is released when the run finishes.
        # Every entry point (API, CLI, evaluations, tests) opens a trace, so this is also where
        # the process-wide observers are installed.
        observers.install()
        self.ctx = ctx.ROOT.child(f"run {self.run_id}")
        # How a cancellation is recorded: a client that went away unless the caller says otherwise.
        self.cancel_status, self.cancel_outcome = "cancelled", "client_closed"
        self.seq = 0
        self._lock = threading.Lock()
        self._t0 = time.perf_counter()
        self._closed = False
        self._done = False
        self.final_text: Optional[str] = None

    @property
    def finished(self) -> bool:
        return self._done

    def event(self, kind: str, data: Any) -> None:
        with self._lock:
            if self._closed:
                return
            self.seq += 1
            seq = self.seq
            if self.recorder:
                self.recorder.event(kind, data, seq=seq)
            # Raised as (seq, kind, data) under this lock, so subscribers see frames in seq order
            self.ctx.emit("frame", seq, kind, data)

    def finish(self, status: str, outcome: Optional[str], final_text: str = "",
               path: Optional[str] = None, domain: Optional[str] = None,
               escalated: bool = False, error: Optional[str] = None,
               tools: Optional[list] = None) -> None:
        """`tools` is the answer's tool digest [{name, args, ok, rows}], kept with the run so
        a later question in the same session can be given it as background."""
        if self._done:
            return
        self._done = True
        self.final_text = final_text
        self.root.output({"final_text": final_text})
        self.root.set(status=status, outcome=outcome, path=path, domain=domain, escalated=escalated)
        if status != "completed":
            self.root.fail(outcome or status, error)
        self.root.end()
        summary: Dict[str, Any] = {"status": status, "outcome": outcome,
                                   "total_ms": int((time.perf_counter() - self._t0) * 1000)}
        if self.recorder:
            totals = self.recorder.totals
            summary.update(rounds=totals["rounds"], tool_calls=totals["tool_calls"])
        self.event("run_finished", summary)
        self.event("done", {})
        with self._lock:
            self._closed = True
        self.ctx.emit("run/finish", session_id=self.session_id, status=status,
                      outcome=outcome, error=error)
        if self.recorder:
            self.recorder.finish(status, outcome, final_text, path, domain, escalated, error,
                                 tools=[{k: t.get(k) for k in ("name", "args", "ok", "rows")}
                                        for t in tools or [] if isinstance(t, dict)])
        self.ctx.dispose()


def open_run(session_id: Optional[str], text: str, run_id: Optional[str] = None) -> RunTrace:
    """Start recording one question; never raises."""
    recorder = None
    try:
        from harness.caller import current_caller
        from tools.agent_runs import new_recorder
        caller = current_caller()
        recorder = new_recorder(session_id, text, caller.scope if caller else None, versions(),
                                run_id=run_id)
    except Exception as error:  # noqa: BLE001 recording must not cost an answer
        logger.warning("Agent 运行记录不可用 (本轮不记录): %s", error)
    return RunTrace(recorder, text, run_id, session_id)
