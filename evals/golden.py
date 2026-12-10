# -*- encoding: utf-8 -*-
"""Golden cases: freeze real Agent runs (question, history, tool results, model outputs)
into evals/golden/*.json so they can be replayed without production data.

Usage (from project root; needs the run store, i.e. PG):
    python -m evals.golden export --run <run_id> [--id name] [--type query] [--expect '{"tools_any": [...]}']
    python -m evals.golden record --cases                # run evals/agent_cases.py for real, freeze every turn
    python -m evals.golden record --trajectories [--limit 36]
                                                         # re-ask the questions in logs/trajectories/ in their sessions
                                                         # (sessions of evaluations and smoke tests are skipped)
    python -m evals.golden record --runs 36              # re-ask the newest web questions stored in agent.run
                                                         # (the source once trajectory files are switched off)
    python -m evals.golden refresh                       # freeze every case again from its source run

record runs each question once for real (model tokens, real tools), tags the runs with an
eval batch, then exports them. Multi-turn sessions are asked in order in one session, so
a follow-up is frozen with the history it really had.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "evals" / "golden"


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", text).strip("-")[:60] or "case"


def write_case(case: Dict[str, Any], directory: Path = GOLDEN) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{_slug(case['id'])}.json"
    path.write_text(json.dumps(case, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return path


def load_cases(directory: Path = GOLDEN, only: str = "") -> List[Dict[str, Any]]:
    filters = [f.strip().lower() for f in only.split(",") if f.strip()]
    cases = []
    for path in sorted(directory.glob("*.json")):
        if path.name == "judge_labels.json":
            continue
        case = json.loads(path.read_text(encoding="utf-8"))
        if filters and not any(f in case["id"].lower() or f in str(case.get("type", "")).lower() for f in filters):
            continue
        cases.append(case)
    return cases


def export(run_id: str, case_id: Optional[str] = None, case_type: str = "auto",
           expect: Optional[Dict[str, Any]] = None, source: str = "manual") -> Path:
    from evals.replay import case_from_run
    from tools.agent_runs import run_payload
    run = run_payload(run_id)
    if run is None:
        raise SystemExit(f"找不到运行 {run_id}")
    if run.get("status") == "running":
        raise SystemExit(f"运行 {run_id} 还没结束")
    case = case_from_run(run, case_id or f"run-{run_id[:8]}", case_type, expect, source)
    return write_case(case)


def _ask(text: str, session_id: str, batch: str) -> str:
    """One real question in a session; returns its run id."""
    from harness import loop, run_trace
    import tools.agent_runs as agent_runs
    recorder = agent_runs.new_recorder(session_id, text, None, run_trace.versions(),
                                       tags={"eval_batch_id": batch})
    if recorder is None:
        raise SystemExit("运行记录未就绪 (agent.runs.enabled 或 PG 不可用)，无法录制")
    trace = run_trace.RunTrace(recorder, text)

    async def go():
        async for _ in loop.run_agent_stream(text, session_id, lambda e, d: None, fast_lane=False, trace=trace):
            pass
    from harness import trajectory
    open_turn = trajectory.open_turn
    # Recorded runs live in agent.run with their batch; kept out of the users' trajectories,
    # they are never picked up again as "real questions".
    trajectory.open_turn = lambda *a, **k: (lambda *b: None)
    try:
        asyncio.run(go())
    finally:
        trajectory.open_turn = open_turn
    return trace.run_id


_NOT_USERS = ("golden-", "eval-", "smoke-")   # sessions made by evaluations and smoke tests


def _stored_sessions(limit: int) -> List[Tuple[str, List[str]]]:
    """The newest web questions in agent.run, grouped by session, each session in order."""
    from tools.agent_runs import user_questions
    sessions: Dict[str, List[Tuple[str, str]]] = {}
    for row in user_questions(limit):
        sessions.setdefault(row["session_id"], []).append((str(row["created_at"]), row["input_text"]))
    return [(sid, [text for _, text in sorted(turns)]) for sid, turns in sessions.items()]


def refresh(directory: Path = GOLDEN) -> List[Path]:
    """Freeze every case again from its source run, keeping its id, type, expectations and source."""
    written = []
    for case in load_cases(directory):
        if not case.get("source_run_id"):
            continue
        written.append(export(case["source_run_id"], case["id"], case.get("type", "auto"),
                              case.get("expect") or {}, case.get("source", "manual")))
    return written


def _trajectory_sessions(limit: int) -> List[Tuple[str, List[str]]]:
    """Questions of logs/trajectories/*.jsonl grouped by session, each session in order."""
    tdir = ROOT / "logs" / "trajectories"
    sessions: Dict[str, List[Tuple[str, str]]] = {}
    for path in sorted(tdir.glob("*.jsonl")):
        session = path.name.split("_")[0]
        if session.startswith(_NOT_USERS):
            continue
        for line in path.open(encoding="utf-8"):
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("event") == "turn_start" and event.get("text"):
                sessions.setdefault(session, []).append((event.get("ts") or path.name, str(event["text"])))
                break
    ordered = [(sid, [text for _, text in sorted(turns)]) for sid, turns in sessions.items()]
    picked, count = [], 0
    for sid, questions in ordered:
        if limit and count >= limit:
            break
        picked.append((sid, questions[: max(0, limit - count)] if limit else questions))
        count += len(picked[-1][1])
    return picked


def record(sessions: List[Tuple[str, str, List[Dict[str, Any]]]], batch: str, source: str) -> List[Path]:
    """sessions: (case id prefix, type, turns [{q, expect...}]); every turn becomes a case."""
    from tools.agent_runs import flush_run_store
    written = []
    for prefix, case_type, turns in sessions:
        session_id = f"golden-{batch}-{_slug(prefix)}"
        run_ids = []
        for turn in turns:
            run_ids.append(_ask(turn["q"], session_id, batch))
            print(f"  录制 {prefix} #{len(run_ids)}: {turn['q'][:40]}")
        flush_run_store(30)
        for index, (run_id, turn) in enumerate(zip(run_ids, turns), 1):
            expect = {k: v for k, v in turn.items() if k != "q"}
            case_id = prefix if len(turns) == 1 else f"{prefix}-{index}"
            written.append(export(run_id, case_id, case_type, expect, source))
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description="金标集：从真实运行冻结评测用例")
    sub = parser.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("export", help="把一次已结束的运行冻结成用例")
    ex.add_argument("--run", required=True)
    ex.add_argument("--id")
    ex.add_argument("--type", default="auto")
    ex.add_argument("--expect", default="{}", help="JSON：tools_any / contains_any / must_cite …")
    sub.add_parser("refresh", help="按 source_run_id 重新冻结全部用例 (保留 id/类型/断言)")
    rec = sub.add_parser("record", help="真实运行一批问题并冻结")
    rec.add_argument("--cases", action="store_true", help="evals/agent_cases.py 的用例")
    rec.add_argument("--trajectories", action="store_true", help="logs/trajectories 里的真实问题")
    rec.add_argument("--runs", type=int, default=0, help="agent.run 里最新的 N 个网页端真实问题")
    rec.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

    from core.config import get_config
    get_config()                                   # loads .env: PG and model settings
    from tools.agent_runs import prepare_run_store
    prepare_run_store()

    if args.cmd == "export":
        print(export(args.run, args.id, args.type, json.loads(args.expect)))
        return 0
    if args.cmd == "refresh":
        paths = refresh()
        print(f"重新冻结 {len(paths)} 条用例")
        return 0
    batch = "golden-" + datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    sessions: List[Tuple[str, str, List[Dict[str, Any]]]] = []
    if args.cases:
        from evals.agent_cases import AGENT_CASES
        sessions += [(c["id"], c["type"], c["turns"]) for c in AGENT_CASES]
    if args.trajectories:
        sessions += [(f"traj-{sid}", "auto", [{"q": q} for q in questions])
                     for sid, questions in _trajectory_sessions(args.limit)]
    if args.runs:
        sessions += [(f"run-{sid}", "auto", [{"q": q} for q in questions])
                     for sid, questions in _stored_sessions(args.runs)]
    if args.limit and args.cases:
        sessions = sessions[: args.limit]
    if not sessions:
        parser.error("record 需要 --cases、--trajectories 或 --runs")
    paths = record(sessions, batch, "agent_cases" if args.cases else "real")
    print(f"写入 {len(paths)} 条用例到 {GOLDEN} (批次 {batch})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
