"""Agent run persistence: run rows, event log, spans and their payloads, written in batches."""
from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List, Optional, Tuple

from storage.pg import PgClient

_INSERT_RUN = """
INSERT INTO agent.run (run_id, session_id, caller_scope, input_text, status, versions, created_at,
                       eval_batch_id, replay_of)
VALUES (%s, %s, %s, %s, 'running', %s::jsonb, %s, %s, %s)
ON CONFLICT (run_id) DO NOTHING
"""

_INSERT_EVENT = """
INSERT INTO agent.run_event (run_id, seq, type, data, ts) VALUES (%s, %s, %s, %s::jsonb, %s)
ON CONFLICT (run_id, seq) DO NOTHING
"""

_INSERT_SPAN = """
INSERT INTO agent.span (span_id, run_id, parent_id, kind, name, round_no, status,
                        started_at, ended_at, duration_ms, attrs, input_ref, output_ref)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb)
ON CONFLICT (span_id) DO NOTHING
"""

_UPSERT_BLOB = """
INSERT INTO agent.blob (sha256, content, bytes) VALUES (%s, %s::jsonb, %s)
ON CONFLICT (sha256) DO UPDATE SET last_seen_at = now()
"""

_FINISH_RUN = """
UPDATE agent.run SET status=%s, outcome=%s, path=%s, domain=%s, escalated=%s, final_text=%s,
       tools=%s::jsonb, rounds=%s, llm_calls=%s, tool_calls=%s, tool_failures=%s, prompt_tokens=%s,
       completion_tokens=%s, cached_tokens=%s, first_delta_ms=%s, total_ms=%s, error=%s,
       finished_at=%s
 WHERE run_id=%s
"""

FINISH_FIELDS = ("status", "outcome", "path", "domain", "escalated", "final_text", "tools", "rounds",
                 "llm_calls", "tool_calls", "tool_failures", "prompt_tokens", "completion_tokens",
                 "cached_tokens", "first_delta_ms", "total_ms", "error", "finished_at")


def _json(value: Any) -> Any:
    return None if value is None else json.dumps(value, ensure_ascii=False)


_UPSERT_SESSION = """
INSERT INTO agent.session (session_id, caller_scope, stock_slots, updated_at)
VALUES (%s, %s, %s::jsonb, %s)
ON CONFLICT (session_id) DO UPDATE SET stock_slots = EXCLUDED.stock_slots, updated_at = EXCLUDED.updated_at
"""


def write_batch(runs: Iterable[Dict[str, Any]], events: Iterable[Tuple], spans: Iterable[Dict[str, Any]],
                blobs: Dict[str, str], finishes: Iterable[Dict[str, Any]],
                sessions: Iterable[Dict[str, Any]] = ()) -> None:
    """One transaction for everything a flush collected, in dependency-free order:
    runs first, then their events, spans and payloads, then the final run updates."""
    runs, events, spans, finishes, sessions = list(runs), list(events), list(spans), list(finishes), list(sessions)
    with PgClient() as pg:
        if runs:
            pg.executemany(_INSERT_RUN, [
                (r["run_id"], r["session_id"], r["caller_scope"], r["input_text"],
                 _json(r["versions"]), r["created_at"], r.get("eval_batch_id"), r.get("replay_of"))
                for r in runs])
        if blobs:
            pg.executemany(_UPSERT_BLOB, [
                (sha, text, len(text.encode("utf-8"))) for sha, text in blobs.items()])
        if events:
            pg.executemany(_INSERT_EVENT, [
                (run_id, seq, kind, data, ts) for run_id, seq, kind, data, ts in events])
        if spans:
            pg.executemany(_INSERT_SPAN, [
                (s["span_id"], s["run_id"], s["parent_id"], s["kind"], s["name"], s["round_no"],
                 s["status"], s["started_at"], s["ended_at"], s["duration_ms"], _json(s["attrs"]),
                 _json(s["input_ref"]), _json(s["output_ref"])) for s in spans])
        if finishes:
            pg.executemany(_FINISH_RUN, [
                tuple(_json(f.get(name)) if name == "tools" else f.get(name) for name in FINISH_FIELDS)
                + (f["run_id"],) for f in finishes])
        if sessions:
            pg.executemany(_UPSERT_SESSION, [
                (s["session_id"], s["caller_scope"], _json(s["stock_slots"]), s["updated_at"])
                for s in sessions])


_INTERRUPT_RUNS = """
WITH closed AS (
    UPDATE agent.run SET status='interrupted', outcome='server_restart', finished_at=now()
     WHERE status='running'
    RETURNING run_id
), last AS (
    SELECT c.run_id, COALESCE(MAX(e.seq), 0) AS seq
      FROM closed c LEFT JOIN agent.run_event e ON e.run_id = c.run_id
     GROUP BY c.run_id
)
INSERT INTO agent.run_event (run_id, seq, type, data, ts)
SELECT run_id, seq + 1, 'error', '{"message": "服务重启，回答中断，可重试"}'::jsonb, now() FROM last
UNION ALL
SELECT run_id, seq + 2, 'run_finished', '{"status": "interrupted", "outcome": "server_restart"}'::jsonb, now() FROM last
UNION ALL
SELECT run_id, seq + 3, 'done', '{}'::jsonb, now() FROM last
"""


def mark_interrupted() -> int:
    """Runs left 'running' by a process that exited will never finish: close them, and end
    their event logs the way every run ends (error, run_finished, done) so a subscriber
    replaying one is told the answer was cut off. Returns how many runs were closed."""
    with PgClient() as pg:
        return pg.execute(_INTERRUPT_RUNS) // 3


def purge_blobs(days: int) -> int:
    """Delete payloads nobody stored or reused for `days` days."""
    with PgClient() as pg:
        return pg.execute("DELETE FROM agent.blob WHERE last_seen_at < now() - make_interval(days => %s)",
                          (int(days),))


def runs_overview(limit: int = 50) -> List[Dict[str, Any]]:
    """Newest runs with their totals, for diagnostics."""
    with PgClient(read_only=True) as pg:
        return pg.fetch_all(
            "SELECT run_id::text, session_id, input_text, status, outcome, path, domain, rounds, llm_calls, "
            "tool_calls, tool_failures, prompt_tokens, completion_tokens, first_delta_ms, total_ms, "
            "created_at FROM agent.run ORDER BY created_at DESC LIMIT %s", (int(limit),))


def spans_of_run(run_id: str) -> List[Dict[str, Any]]:
    """A run's spans in start order, for diagnostics."""
    with PgClient(read_only=True) as pg:
        return pg.fetch_all(
            "SELECT span_id::text, parent_id::text, kind, name, round_no, status, duration_ms, attrs "
            "FROM agent.span WHERE run_id=%s ORDER BY started_at, ended_at", (run_id,))


def run_head(run_id: str) -> Optional[Dict[str, Any]]:
    """Owner, session and state of one run, or None."""
    with PgClient(read_only=True) as pg:
        rows = pg.fetch_all(
            "SELECT run_id::text, session_id, caller_scope, status, outcome FROM agent.run "
            "WHERE run_id=%s", (run_id,))
    return rows[0] if rows else None


def events_after(run_id: str, after: int = 0, limit: int = 20000) -> List[Dict[str, Any]]:
    """A run's frames with seq > after, in order."""
    with PgClient(read_only=True) as pg:
        return pg.fetch_all(
            "SELECT seq, type, data, extract(epoch FROM ts) AS ts FROM agent.run_event "
            "WHERE run_id=%s AND seq > %s ORDER BY seq LIMIT %s", (run_id, int(after), int(limit)))


def runs_of_session(session_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    """The newest `limit` runs of a session, oldest first."""
    with PgClient(read_only=True) as pg:
        rows = pg.fetch_all(
            "SELECT run_id::text, input_text, status, outcome, final_text, created_at, finished_at "
            "FROM agent.run WHERE session_id=%s ORDER BY created_at DESC LIMIT %s",
            (session_id, int(limit)))
    return list(reversed(rows))


def session_turns(session_id: str, limit: int = 12) -> List[Dict[str, Any]]:
    """The last `limit` finished runs of a session, oldest first: question, answer, tools."""
    with PgClient(read_only=True) as pg:
        rows = pg.fetch_all(
            "SELECT input_text, final_text, tools, status, extract(epoch FROM created_at) AS ts "
            "FROM agent.run WHERE session_id=%s AND status <> 'running' "
            "ORDER BY created_at DESC LIMIT %s", (session_id, int(limit)))
    return list(reversed(rows))


def session_stocks(session_id: str) -> Optional[List[Any]]:
    """A session's stock slots, or None when the session has none stored."""
    with PgClient(read_only=True) as pg:
        row = pg.fetch_one("SELECT stock_slots FROM agent.session WHERE session_id=%s", (session_id,))
    return None if row is None else row["stock_slots"]


def recent_runs(caller_scope: Optional[str], limit: int = 5, keyword: str = "") -> List[Dict[str, Any]]:
    """Finished runs, newest first; only the caller's own unless caller_scope is None (local CLI)."""
    where, params = ["status <> 'running'"], []
    if caller_scope is not None:
        where.append("caller_scope = %s")
        params.append(caller_scope)
    if keyword:
        where.append("(input_text ILIKE %s OR final_text ILIKE %s)")
        params += [f"%{keyword}%"] * 2
    with PgClient(read_only=True) as pg:
        return pg.fetch_all(
            "SELECT session_id, input_text, final_text, status, created_at FROM agent.run "
            f"WHERE {' AND '.join(where)} ORDER BY created_at DESC LIMIT %s", (*params, int(limit)))


def run_with_payloads(run_id: str) -> Optional[Dict[str, Any]]:
    """One run with every span's input and output read back from agent.blob: what an
    evaluation case is frozen from. Spans in start order; None if there is no such run."""
    with PgClient(read_only=True) as pg:
        run = pg.fetch_one(
            "SELECT run_id::text, session_id, caller_scope, input_text, status, outcome, path, domain, "
            "final_text, versions, created_at FROM agent.run WHERE run_id=%s", (run_id,))
        if run is None:
            return None
        spans = pg.fetch_all(
            "SELECT span_id::text, parent_id::text, kind, name, round_no, status, attrs, input_ref, output_ref "
            "FROM agent.span WHERE run_id=%s ORDER BY started_at, ended_at", (run_id,))
        shas = set()
        for span in spans:
            for ref in (span["input_ref"], span["output_ref"]):
                if isinstance(ref, str):
                    shas.add(ref)
                elif isinstance(ref, dict):
                    shas.update(sha for sha in ref.get("messages") or () if isinstance(sha, str))
        blobs = {}
        if shas:
            blobs = {row["sha256"]: row["content"] for row in pg.fetch_all(
                "SELECT sha256, content FROM agent.blob WHERE sha256 = ANY(%s)", (list(shas),))}

    def resolve(ref: Any) -> Any:
        if isinstance(ref, str):
            return blobs.get(ref)
        if isinstance(ref, dict) and "messages" in ref:
            return [blobs.get(sha) for sha in ref["messages"]]
        return ref

    for span in spans:
        span["input"] = resolve(span.pop("input_ref"))
        span["output"] = resolve(span.pop("output_ref"))
    run["spans"] = spans
    return run


def user_questions(limit: int = 36) -> List[Dict[str, Any]]:
    """The newest answered questions people asked on the web (no evaluation runs, no CLI)."""
    with PgClient(read_only=True) as pg:
        return pg.fetch_all(
            "SELECT session_id, input_text, created_at FROM agent.run "
            "WHERE status = 'completed' AND eval_batch_id IS NULL AND caller_scope IS NOT NULL "
            "AND session_id IS NOT NULL ORDER BY created_at DESC LIMIT %s", (int(limit),))
