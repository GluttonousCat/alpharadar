"""Sessions survive a restart: history comes back from stored runs, stock slots from agent.session."""
import pytest

import tools.agent_runs as agent_runs
from harness import session
from harness.caller import Caller, as_caller


@pytest.fixture
def store(monkeypatch):
    """A run store with two finished runs for session s-old, counting reads and writes."""
    calls = {"turns": 0, "saved": []}
    stocks = {"s-old": [["300308.SZ", "中际旭创"]]}

    def session_turns(session_id, limit):
        calls["turns"] += 1
        if session_id != "s-old":
            return []
        return [
            {"input_text": "中际旭创2025年报净利润", "final_text": "净利润 98 亿元。",
             "tools": [{"name": "query_financials", "args": {"stock": "中际旭创"}, "ok": True, "rows": 4}],
             "status": "completed", "ts": 1.0},
            {"input_text": "被停掉的问题", "final_text": None, "tools": None, "status": "cancelled", "ts": 2.0},
        ]

    monkeypatch.setattr(agent_runs, "store_ready", lambda: True)
    monkeypatch.setattr(agent_runs, "session_turns", session_turns)
    monkeypatch.setattr(agent_runs, "load_session_stocks", lambda sid: stocks.get(sid))
    monkeypatch.setattr(agent_runs, "save_session_stocks",
                        lambda sid, scope, items: calls["saved"].append((sid, scope, list(items))))
    for sid in ("s-old", "s-new"):
        session.reset(sid)
        session._SLOTS.pop(sid, None)
    yield calls
    for sid in ("s-old", "s-new"):
        session.reset(sid)
        session._SLOTS.pop(sid, None)


def test_history_is_rebuilt_from_stored_runs_once(store):
    messages = session.get_messages("s-old")
    assert messages[0] == {"role": "user", "content": "中际旭创2025年报净利润"}
    assert messages[1] == {"role": "assistant", "content": "净利润 98 亿元。"}
    assert messages[-1]["role"] == "system" and "query_financials" in messages[-1]["content"]
    assert "被停掉的问题" not in [m["content"] for m in messages]   # an unanswered question is not context
    session.append_user("s-old", "环比呢")
    session.get_messages("s-old")
    assert store["turns"] == 1                                     # cached after the first read


def test_a_follow_up_after_restart_keeps_the_earlier_turns(store):
    session.append_user("s-old", "环比呢")          # first touch since the restart
    session.append_assistant("s-old", "环比增长 12%。", [])
    contents = [m["content"] for m in session.get_messages("s-old") if m["role"] != "system"]
    assert contents == ["中际旭创2025年报净利润", "净利润 98 亿元。", "环比呢", "环比增长 12%。"]


def test_an_idle_cache_entry_is_dropped_and_read_back(store):
    session.get_messages("s-old")
    with session._LOCK:
        for turn in session._STORE["s-old"]:
            turn["ts"] -= session.TTL_SECONDS + 1
    assert session.get_messages("s-old")[0]["content"] == "中际旭创2025年报净利润"
    assert store["turns"] == 2


def test_a_failing_store_means_no_history_not_an_error(store, monkeypatch):
    def broken(session_id, limit):
        raise RuntimeError("PG down")
    monkeypatch.setattr(agent_runs, "session_turns", broken)
    assert session.get_messages("s-new") == []


def test_stock_slots_are_saved_with_the_owner_and_read_back(store):
    assert session.get_session_stocks("s-old") == [("300308.SZ", "中际旭创")]
    with as_caller(Caller(scope="user-7-")):
        session.set_session_stocks("s-new", [("600519.SH", "贵州茅台")])
    assert store["saved"] == [("s-new", "user-7-", [("600519.SH", "贵州茅台")])]
    assert session.get_session_stocks("s-new") == [("600519.SH", "贵州茅台")]


def test_session_history_tool_reads_the_callers_runs(monkeypatch):
    from datetime import datetime
    from harness.mcp.tools.entity import get_session_history
    seen = []

    def recent_runs(scope, limit, keyword):
        seen.append((scope, limit, keyword))
        return [{"session_id": "user-7-c1", "input_text": "茅台怎么样", "final_text": "长期看好",
                 "status": "completed", "created_at": datetime(2026, 12, 9, 9, 0, 0)}]
    monkeypatch.setattr(agent_runs, "store_ready", lambda: True)
    monkeypatch.setattr(agent_runs, "recent_runs", recent_runs)
    with as_caller(Caller(scope="user-7-")):
        result = get_session_history(limit=3, keyword="茅台")
    assert seen == [("user-7-", 3, "茅台")]
    assert result["turns"] == [{"time": "2026-12-09 09:00:00", "session": "user-7-c1",
                                "question": "茅台怎么样", "answer_brief": "长期看好"}]


def test_a_finished_run_keeps_its_tool_digest():
    items = []
    recorder = agent_runs.RunRecorder(items.append, "s1", "问题")
    recorder.finish("completed", "answered", "答", tools=[{"name": "t", "args": {}, "ok": True, "rows": 1}])
    [finish] = [payload for kind, payload in items if kind == "finish"]
    assert finish["tools"] == [{"name": "t", "args": {}, "ok": True, "rows": 1}]


def test_the_writer_keeps_the_latest_slots_of_a_session():
    written = []
    writer = agent_runs._Writer.__new__(agent_runs._Writer)
    writer.dropped, writer._last_warning = 0, 0.0
    writer.write = lambda *args: written.append(args)
    writer.flush_items([("session", {"session_id": "s", "stock_slots": [["a", "A"]]}),
                        ("session", {"session_id": "s", "stock_slots": [["b", "B"]]})])
    assert written[0][5] == [{"session_id": "s", "stock_slots": [["b", "B"]]}]
