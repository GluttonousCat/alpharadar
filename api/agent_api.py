"""Authenticated Agent entry points: start a run, follow it, stop it, list a session's runs.

A run belongs to the account that started it: its session id is scoped by the user id,
and every read checks the caller scope it was recorded with. Following a run is only a
subscription; disconnecting never stops it (see harness/runs.py).
"""
from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query
from fastapi.responses import StreamingResponse

from api.deps import get_current_user
from api.events import HEARTBEAT, run_frame, sse as _sse
from api.schemas import AgentChatRequest
from core.security import TokenPayload

agent_router = APIRouter(prefix="/api/v1", tags=["agent"])

_SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
_BUSY = "这个对话还有回答在生成，请等它结束或先停止"


def _scope(current: TokenPayload) -> str:
    return f"user-{current.user_id}-"


def _session(current: TokenPayload, client_session: Optional[str]) -> Optional[str]:
    # Client IDs are scoped by the authenticated identity; guessing another ID
    # must never expose another user's history, stock slots or trajectory.
    return f"{_scope(current)}{client_session}" if client_session else None


def _caller(current: TokenPayload):
    from harness.caller import Caller
    # Every tool of this conversation sees who is asking: another account's
    # trajectories and files outside the platform stay out of reach.
    return Caller(scope=_scope(current), role=current.role)


def _run_id(value: str) -> str:
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise HTTPException(404, "回答不存在") from None


def _follow(manager, run_id: str, after: int):
    async def gen():
        async for frame in manager.follow(run_id, after):
            if frame is None:
                yield HEARTBEAT
            else:
                yield run_frame(run_id, *frame)
    return StreamingResponse(gen(), media_type="text/event-stream", headers=_SSE_HEADERS)


@agent_router.post("/agent/runs")
async def create_run(request: AgentChatRequest, current: TokenPayload = Depends(get_current_user)):
    """Start answering {text, session_id}; returns {run_id} at once. 409 while the same
    conversation still has an answer in progress."""
    from harness.runs import SessionBusy, get_manager
    try:
        run = get_manager().start(request.text, _session(current, request.session_id), _caller(current))
    except SessionBusy:
        raise HTTPException(409, _BUSY) from None
    return {"run_id": run.run_id}


@agent_router.get("/agent/runs/{run_id}/events")
async def run_events(run_id: str, after: int = Query(0, ge=0),
                     last_event_id: Optional[str] = Header(None),
                     current: TokenPayload = Depends(get_current_user)):
    """SSE: the run's frames after seq `after` (or Last-Event-ID), then live ones, ending
    with run_finished and done. Events: run_started / stage / tool_call / data / delta /
    error / run_finished / done; unknown types may be added and should be ignored."""
    from harness.runs import RunNotFound, get_manager
    run_id = _run_id(run_id)
    if last_event_id and last_event_id.isdigit():
        after = max(after, int(last_event_id))
    manager = get_manager()
    try:
        await manager.check(run_id, _scope(current))
    except RunNotFound:
        raise HTTPException(404, "回答不存在") from None
    return _follow(manager, run_id, after)


@agent_router.post("/agent/runs/{run_id}/cancel")
async def cancel_run(run_id: str, current: TokenPayload = Depends(get_current_user)):
    """The stop button: the only thing that ends a run early. {cancelled: false} when it
    had already ended."""
    from harness.runs import RunNotFound, get_manager
    run_id = _run_id(run_id)
    manager = get_manager()
    if manager.active(run_id) is not None:
        try:
            return {"cancelled": manager.cancel(run_id, _scope(current))}
        except RunNotFound:
            raise HTTPException(404, "回答不存在") from None
    # Not in memory: it ended a while ago, or there is no such run of this caller.
    try:
        await manager.check(run_id, _scope(current))
    except RunNotFound:
        raise HTTPException(404, "回答不存在") from None
    return {"cancelled": False}


@agent_router.get("/agent/sessions/{session_id}")
async def agent_session(session_id: str = Path(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$"),
                        current: TokenPayload = Depends(get_current_user)):
    """A conversation's runs, oldest first, for rebuilding it after a reload."""
    from harness.runs import get_manager
    runs = await get_manager().session(_session(current, session_id))
    return {"session_id": session_id, "runs": runs}


@agent_router.post("/agent/stream")
async def agent_stream_endpoint(request: AgentChatRequest,
                                current: TokenPayload = Depends(get_current_user)):
    """Compatibility entry: start a run and follow it on the same response.

    Request: {text, session_id} — session_id is generated by the frontend and
    carried throughout (multi-turn context)
    Events: run_started / stage / tool_call / data(intent=agent) / delta / error /
    run_finished / done. Closing the connection no longer stops the answer; POST
    /agent/runs/{run_id}/cancel does (run_id is on every frame).
    """
    from harness.runs import SessionBusy, get_manager
    manager = get_manager()
    try:
        run = manager.start(request.text, _session(current, request.session_id), _caller(current))
    except SessionBusy:
        async def busy():
            yield _sse("error", {"message": _BUSY})
            yield _sse("done", {})
        return StreamingResponse(busy(), media_type="text/event-stream", headers=_SSE_HEADERS)
    return _follow(manager, run.run_id, 0)
