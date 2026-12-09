"""One Agent run's record: its root span, its event log and how it ended (persisted by tools.agent_runs).

run_agent_stream opens a RunTrace per question, tees every SSE frame into it,
hands its root span to the paths below, and finishes it exactly once with a status
and an outcome. Without a recorder (recording off, store not ready) every method is
a no-op and the root span is core.tracing.NULL.
"""
from __future__ import annotations

import hashlib
import inspect
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

from core import tracing
from core.config import get_config
from core.logger import get_logger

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
    def __init__(self, recorder: Any, text: str):
        self.recorder = recorder
        self.root = tracing.root(recorder, recorder.run_id, "agent_run") if recorder else tracing.NULL
        self.root.input({"text": text})
        self._done = False

    @property
    def run_id(self) -> Optional[str]:
        return self.recorder.run_id if self.recorder else None

    def event(self, kind: str, data: Any) -> None:
        if self.recorder:
            self.recorder.event(kind, data)

    def finish(self, status: str, outcome: Optional[str], final_text: str = "",
               path: Optional[str] = None, domain: Optional[str] = None,
               escalated: bool = False, error: Optional[str] = None) -> None:
        if self._done:
            return
        self._done = True
        self.root.output({"final_text": final_text})
        self.root.set(status=status, outcome=outcome, path=path, domain=domain, escalated=escalated)
        if status != "completed":
            self.root.fail(outcome or status, error)
        self.root.end()
        if self.recorder:
            self.recorder.finish(status, outcome, final_text, path, domain, escalated, error)


def open_run(session_id: Optional[str], text: str) -> RunTrace:
    """Start recording one question; never raises."""
    recorder = None
    try:
        from harness.caller import current_caller
        from tools.agent_runs import new_recorder
        caller = current_caller()
        recorder = new_recorder(session_id, text, caller.scope if caller else None, versions())
    except Exception as error:  # noqa: BLE001 recording must not cost an answer
        logger.warning("Agent 运行记录不可用 (本轮不记录): %s", error)
    return RunTrace(recorder, text)
