"""Agent run persistence: run rows, event log, spans and their payloads, written in batches."""
from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List, Tuple

from storage.pg import PgClient

_INSERT_RUN = """
INSERT INTO agent.run (run_id, session_id, caller_scope, input_text, status, versions, created_at)
VALUES (%s, %s, %s, %s, 'running', %s::jsonb, %s)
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
       rounds=%s, llm_calls=%s, tool_calls=%s, tool_failures=%s, prompt_tokens=%s,
       completion_tokens=%s, cached_tokens=%s, first_delta_ms=%s, total_ms=%s, error=%s,
       finished_at=%s
 WHERE run_id=%s
"""

FINISH_FIELDS = ("status", "outcome", "path", "domain", "escalated", "final_text", "rounds",
                 "llm_calls", "tool_calls", "tool_failures", "prompt_tokens", "completion_tokens",
                 "cached_tokens", "first_delta_ms", "total_ms", "error", "finished_at")


def _json(value: Any) -> Any:
    return None if value is None else json.dumps(value, ensure_ascii=False)


def write_batch(runs: Iterable[Dict[str, Any]], events: Iterable[Tuple], spans: Iterable[Dict[str, Any]],
                blobs: Dict[str, str], finishes: Iterable[Dict[str, Any]]) -> None:
    """One transaction for everything a flush collected, in dependency-free order:
    runs first, then their events, spans and payloads, then the final run updates."""
    runs, events, spans, finishes = list(runs), list(events), list(spans), list(finishes)
    with PgClient() as pg:
        if runs:
            pg.executemany(_INSERT_RUN, [
                (r["run_id"], r["session_id"], r["caller_scope"], r["input_text"],
                 _json(r["versions"]), r["created_at"]) for r in runs])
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
                tuple(f.get(name) for name in FINISH_FIELDS) + (f["run_id"],) for f in finishes])


def mark_interrupted() -> int:
    """Runs left 'running' by a process that exited: they will never finish."""
    with PgClient() as pg:
        return pg.execute(
            "UPDATE agent.run SET status='interrupted', outcome='server_restart', finished_at=now() "
            "WHERE status='running'")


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
