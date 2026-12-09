"""Runs outlive their subscribers: replay, live follow, one run per session, the slot limit and the stop button."""
import asyncio
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import tools.agent_runs as agent_runs
from harness import loop, run_trace, runs
from harness.caller import Caller


@pytest.fixture
def agent(monkeypatch):
    """A stand-in Agent loop: says one thing, waits for `gate`, then answers."""
    items = []
    monkeypatch.setattr(run_trace, "versions", lambda: {})
    monkeypatch.setattr(agent_runs, "new_recorder",
                        lambda session_id, text, scope=None, versions=None, run_id=None:
                        agent_runs.RunRecorder(items.append, session_id, text, scope, versions, run_id))
    state = {"gate": None, "started": []}

    async def fake_stream(text, session_id, sse, fast_lane=None, use_subagent=True, trace=None):
        state["started"].append(text)
        try:
            trace.event("stage", {"stage": "agent", "message": f"想想 {text}"})
            yield None
            if state["gate"] is not None:
                await state["gate"].wait()
            trace.event("delta", {"text": f"答 {text}"})
            yield None
        except asyncio.CancelledError:
            trace.finish(trace.cancel_status, trace.cancel_outcome)
            raise
        trace.finish("completed", "answered", f"答 {text}")
    monkeypatch.setattr(loop, "run_agent_stream", fake_stream)
    return state, items


async def _collect(manager, run_id, after=0):
    return [frame async for frame in manager.follow(run_id, after) if frame is not None]


def _kinds(frames):
    return [kind for _, kind, *_ in frames]


def test_a_run_finishes_without_subscribers_and_replays_from_any_seq(agent):
    state, items = agent

    async def go():
        manager = runs.RunManager(4)
        run = manager.start("问题", "s1", Caller(scope="user-1-"))
        await run.task
        everything = await _collect(manager, run.run_id)
        tail = await _collect(manager, run.run_id, after=2)
        return run, everything, tail

    run, everything, tail = asyncio.run(go())
    assert _kinds(everything) == ["run_started", "stage", "delta", "run_finished", "done"]
    assert [seq for seq, *_ in everything] == [1, 2, 3, 4, 5]
    assert [seq for seq, *_ in tail] == [3, 4, 5]
    stored = [payload for kind, payload in items if kind == "event"]
    assert [(seq, kind) for _, seq, kind, *_ in stored] == [(f[0], f[1]) for f in everything]
    [finish] = [payload for kind, payload in items if kind == "finish"]
    assert (finish["run_id"], finish["status"]) == (run.run_id, "completed")


def test_a_subscriber_that_leaves_does_not_stop_the_run(agent):
    state, _ = agent

    async def go():
        state["gate"] = asyncio.Event()
        manager = runs.RunManager(4)
        run = manager.start("问题", "s1", Caller(scope="user-1-"))
        stream = manager.follow(run.run_id)
        first = await stream.__anext__()
        await stream.aclose()                       # the page went away
        state["gate"].set()
        await run.task
        return first, await _collect(manager, run.run_id, after=first[0]), run

    first, rest, run = asyncio.run(go())
    assert first[1] == "run_started"
    assert _kinds(rest) == ["stage", "delta", "run_finished", "done"]
    assert rest[-2][2]["status"] == "completed"


def test_one_run_per_session_at_a_time(agent):
    state, _ = agent

    async def go():
        state["gate"] = asyncio.Event()
        manager = runs.RunManager(4)
        first = manager.start("一", "s1", Caller(scope="user-1-"))
        with pytest.raises(runs.SessionBusy) as busy:
            manager.start("二", "s1", Caller(scope="user-1-"))
        other = manager.start("三", "s2", Caller(scope="user-1-"))
        state["gate"].set()
        await asyncio.gather(first.task, other.task)
        again = manager.start("四", "s1", Caller(scope="user-1-"))
        await again.task
        return busy.value.run_id, first.run_id

    busy_id, first_id = asyncio.run(go())
    assert busy_id == first_id


def test_runs_past_the_limit_wait_their_turn(agent):
    state, _ = agent

    async def go():
        state["gate"] = asyncio.Event()
        manager = runs.RunManager(1)
        first = manager.start("一", "s1", None)
        await asyncio.sleep(0.01)
        second = manager.start("二", "s2", None)
        await asyncio.sleep(0.01)
        waiting = list(state["started"])
        state["gate"].set()
        await asyncio.gather(first.task, second.task)
        return waiting, await _collect(manager, second.run_id)

    waiting, frames = asyncio.run(go())
    assert waiting == ["一"]
    assert frames[1][1] == "stage" and frames[1][2]["stage"] == "queue"


def test_the_stop_button_cancels_and_says_so(agent):
    state, items = agent

    async def go():
        state["gate"] = asyncio.Event()
        manager = runs.RunManager(4)
        run = manager.start("问题", "s1", Caller(scope="user-1-"))
        await asyncio.sleep(0.01)
        with pytest.raises(runs.RunNotFound):
            manager.cancel(run.run_id, "user-2-")
        assert manager.cancel(run.run_id, "user-1-") is True
        await run.task
        assert manager.cancel(run.run_id, "user-1-") is False
        return await _collect(manager, run.run_id), manager.session_run("s1")

    frames, busy = asyncio.run(go())
    assert _kinds(frames)[-2:] == ["run_finished", "done"]
    assert (frames[-2][2]["status"], frames[-2][2]["outcome"]) == ("cancelled", "user_cancelled")
    assert busy is None
    [finish] = [payload for kind, payload in items if kind == "finish"]
    assert (finish["status"], finish["outcome"]) == ("cancelled", "user_cancelled")


def test_a_queued_run_can_be_stopped_before_it_starts(agent):
    state, _ = agent

    async def go():
        state["gate"] = asyncio.Event()
        manager = runs.RunManager(1)
        first = manager.start("一", "s1", None)
        await asyncio.sleep(0.01)
        second = manager.start("二", "s2", None)
        await asyncio.sleep(0.01)
        manager.cancel(second.run_id, None)
        await second.task
        state["gate"].set()
        await first.task
        return await _collect(manager, second.run_id)

    frames = asyncio.run(go())
    assert frames[-2][2]["outcome"] == "user_cancelled"
    assert state["started"] == ["一"]


def test_shutdown_closes_open_runs_as_interrupted(agent):
    state, _ = agent

    async def go():
        state["gate"] = asyncio.Event()
        manager = runs.RunManager(4)
        run = manager.start("问题", "s1", None)
        await asyncio.sleep(0.01)
        await manager.shutdown()
        return await _collect(manager, run.run_id)

    frames = asyncio.run(go())
    assert _kinds(frames)[-3:] == ["error", "run_finished", "done"]
    assert frames[-2][2]["status"] == "interrupted"


def test_a_run_no_longer_in_memory_is_read_back_from_the_store(agent, monkeypatch):
    monkeypatch.setattr(agent_runs, "run_head",
                        lambda run_id: {"run_id": run_id, "caller_scope": "user-1-", "status": "completed"})
    monkeypatch.setattr(agent_runs, "run_events", lambda run_id, after: [
        {"seq": seq, "type": kind, "data": {}, "ts": 1.0}
        for seq, kind in [(1, "run_started"), (2, "delta"), (3, "run_finished"), (4, "done")] if seq > after])

    async def go():
        manager = runs.RunManager(4)
        await manager.check("r1", "user-1-")
        with pytest.raises(runs.RunNotFound):
            await manager.check("r1", "user-2-")
        return await _collect(manager, "r1", after=1)

    assert _kinds(asyncio.run(go())) == ["delta", "run_finished", "done"]


# ---------- HTTP ----------

@pytest.fixture
def http(agent, monkeypatch):
    from api.agent_api import agent_router
    from api.deps import get_current_user
    from core.security import TokenPayload
    app = FastAPI()
    app.include_router(agent_router)
    user = {"id": 7}
    app.dependency_overrides[get_current_user] = lambda: TokenPayload(
        user_id=user["id"], username="tester", role="user", exp=9999999999)
    monkeypatch.setattr(agent_runs, "run_head", lambda run_id: None)
    with TestClient(app) as client:
        yield client, user


def _frames(text):
    frames = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if not line.startswith(":"))
        if "event" in lines:
            frames.append((int(lines["id"]) if "id" in lines else None, lines["event"], json.loads(lines["data"])))
    return frames


def test_http_start_follow_and_resume(http):
    client, _ = http
    run_id = client.post("/api/v1/agent/runs", json={"text": "问题", "session_id": "c1"}).json()["run_id"]
    frames = _frames(client.get(f"/api/v1/agent/runs/{run_id}/events").text)
    assert [kind for _, kind, _ in frames] == ["run_started", "stage", "delta", "run_finished", "done"]
    assert all(data["run_id"] == run_id and data["seq"] == seq for seq, _, data in frames)
    resumed = _frames(client.get(f"/api/v1/agent/runs/{run_id}/events",
                                 headers={"Last-Event-ID": "3"}).text)
    assert [seq for seq, _, _ in resumed] == [4, 5]
    assert client.post(f"/api/v1/agent/runs/{run_id}/cancel").json() == {"cancelled": False}


def test_http_runs_are_private_to_their_account(http):
    client, user = http
    run_id = client.post("/api/v1/agent/runs", json={"text": "问题", "session_id": "c1"}).json()["run_id"]
    client.get(f"/api/v1/agent/runs/{run_id}/events")
    user["id"] = 8
    assert client.get(f"/api/v1/agent/runs/{run_id}/events").status_code == 404
    assert client.post(f"/api/v1/agent/runs/{run_id}/cancel").status_code == 404
    assert client.get("/api/v1/agent/runs/not-a-uuid/events").status_code == 404


def test_http_compat_stream_carries_run_id_and_ends_with_done(http):
    client, _ = http
    frames = _frames(client.post("/api/v1/agent/stream", json={"text": "问题", "session_id": "c2"}).text)
    assert [kind for _, kind, _ in frames][-2:] == ["run_finished", "done"]
    assert frames[0][2]["run_id"]
