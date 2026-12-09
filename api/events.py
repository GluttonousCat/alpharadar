"""Shared HTTP SSE framing; no business logic."""
import json
from typing import Any

def sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


def run_frame(run_id: str, seq: int, event: str, data: Any, ts: float) -> str:
    """One frame of an Agent run: `id:` is its seq (the browser's Last-Event-ID), and the
    payload carries run_id, seq and ts beside its own fields."""
    payload = dict(data) if isinstance(data, dict) else {"value": data}
    payload.update(run_id=run_id, seq=seq, ts=round(ts, 3))
    return f"id: {seq}\n" + sse(event, payload)


HEARTBEAT = ": ping\n\n"
