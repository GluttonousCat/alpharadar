"""Process-wide observers of the engine's events (harness/ctx.py): what they mean for the
in-process metrics registry behind the Monitor page.

install() hangs one listener per event on ROOT, once per process. Every RunTrace calls it, so
the API server, the CLI, evaluations and tests all get the same wiring. Each engine event
translates into the metrics event it has always been recorded as; the registry's shape and the
Monitor page's data do not change.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any

from core import metrics
from harness import ctx

# Engine event -> the metrics event it is recorded as
_NAMES = {"run/start": "session_start", "round": "session_round", "tool": "tool", "escalate": "escalate"}


def _record(event: str, **data: Any) -> None:
    if event == "run/finish":
        # A cancelled or interrupted run ends too; it used to stay "running" until evicted
        finished = data["status"] == "completed"
        metrics.record("session_end", session_id=data["session_id"], ok=finished,
                       error=None if finished else str(data.get("error") or data.get("outcome"))[:120])
        return
    metrics.record(_NAMES[event], **data)


@lru_cache(maxsize=None)
def install() -> None:
    """Hang the metrics observer on the root context (idempotent within a process)."""
    for event in (*_NAMES, "run/finish"):
        ctx.ROOT.on(event, lambda *args, event=event, **data: _record(event, **data))
