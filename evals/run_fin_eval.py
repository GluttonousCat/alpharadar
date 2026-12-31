# -*- encoding: utf-8 -*-
"""Ask the Agent the questions of evals/fin_cases.py and grade its conclusions.

Usage (from project root; asking needs the real model and PG):
    python -m evals.run_fin_eval                          # ask and grade every question
    python -m evals.run_fin_eval --only cmp,vanke         # by part of the case id
    python -m evals.run_fin_eval --repeat 3               # same question in fresh sessions
    python -m evals.run_fin_eval --no-fast-lane           # force the full Agent loop
    python -m evals.run_fin_eval --record-only            # keep the answers, grade later
    python -m evals.run_fin_eval --from <report.json>     # grade kept answers, no model calls

Report: evals/results/fin_eval_<ts>.json. Exit code: 0 all correct, 1 some not, 2 nothing run.
Cases with a known issue are reported apart and do not change the exit code.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from evals import fin_grader
from evals.fin_cases import FIN_CASES, FinCase

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "evals" / "results"


def grader_ready() -> bool:
    """False while grade() is still the empty stub, so no model call is spent for nothing."""
    try:
        fin_grader.grade(FIN_CASES[0].expect, "", [])
    except NotImplementedError:
        return False
    except Exception:  # noqa: BLE001 written but buggy: let the cases show where
        return True
    return True


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    return str(value)


def _commit() -> str:
    try:
        return subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT, check=True,
                              capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def ask(case: FinCase, run_agent: Callable[..., Dict[str, Any]], session_id: str,
        fast_lane: Optional[bool]) -> Dict[str, Any]:
    started = time.time()
    try:
        result = run_agent(case.question, session_id=session_id, fast_lane=fast_lane)
    except Exception as e:  # noqa: BLE001 one broken run must not lose the others
        result = {"answer": "", "tool_events": [], "tables": [], "error": f"{type(e).__name__}: {e}"}
    row = {"case_id": case.id, "question": case.question, "answer": result.get("answer") or "",
           "tables": result.get("tables") or [],
           "tools": [event.get("tool") for event in result.get("tool_events") or []],
           "error": result.get("error"), "seconds": round(time.time() - started, 1)}
    # Grade what a later --from run will read back, so both give the same verdict
    return json.loads(json.dumps(row, ensure_ascii=False, default=_plain))


def judge(case: FinCase, row: Dict[str, Any]) -> Dict[str, Any]:
    """The row with its verdict. A failed run or a crash in grade() is "error", not a grade."""
    if row.get("error"):
        verdict = {"status": "error", "reasons": [f"运行错误: {row['error']}"]}
    else:
        try:
            result = fin_grader.grade(case.expect, row["answer"], row["tables"])
            verdict = {"status": result.status, "reasons": list(result.reasons)}
        except Exception as e:  # noqa: BLE001
            verdict = {"status": "error", "reasons": [f"判分出错: {type(e).__name__}: {e}"]}
    return {**row, **verdict, "known_issue": case.known_issue}


def summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    counted = [row for row in rows if not row.get("known_issue")]
    return {"graded": len(counted),
            "correct": sum(row["status"] == fin_grader.CORRECT for row in counted),
            "known_issues": len(rows) - len(counted),
            "known_issues_correct": sum(row["status"] == fin_grader.CORRECT
                                        for row in rows if row.get("known_issue"))}


def _write(report: Dict[str, Any], directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"fin_eval_{datetime.now():%Y%m%d_%H%M%S_%f}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("至少为 1")
    return value


def main(argv: Optional[List[str]] = None, run_agent: Optional[Callable[..., Dict[str, Any]]] = None,
         today: Optional[date] = None, results_dir: Path = RESULTS) -> int:
    parser = argparse.ArgumentParser(description="财务问答结论评测")
    parser.add_argument("--only", default="", help="按用例 id 子串过滤, 逗号分隔")
    parser.add_argument("--repeat", type=_positive, default=1, help="每题重复次数")
    parser.add_argument("--no-fast-lane", action="store_true", help="强制全走 Agent 循环")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--record-only", action="store_true", help="只采集回答, 不判分")
    mode.add_argument("--from", dest="source", default="", help="对已采集的报告重新判分, 不调模型")
    args = parser.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

    if not args.record_only and not grader_ready():
        print("evals/fin_grader.py 的 grade() 还没有实现, 未调用模型。\n"
              "先写 grade(), 或用 --record-only 只采集回答。")
        return 2

    wanted = [part.strip() for part in args.only.split(",") if part.strip()]
    cases = {case.id: case for case in FIN_CASES
             if not wanted or any(part in case.id for part in wanted)}

    if args.source:
        kept = json.loads(Path(args.source).read_text(encoding="utf-8"))
        rows = [row for row in kept["results"] if row["case_id"] in cases]
        commit = kept.get("commit")
    else:
        expired = [case for case in cases.values() if case.expired(today or date.today())]
        for case in expired:
            print(f"  - {case.id} 的标准答案已于 {case.valid_until} 到期, 跳过, 请更新题目")
            del cases[case.id]
        if cases and run_agent is None:
            from harness.loop import run_agent
        batch, rows, commit = f"{datetime.now():%Y%m%d%H%M%S}", [], _commit()
        for case in cases.values():
            for turn in range(1, args.repeat + 1):
                rows.append(ask(case, run_agent, f"eval-fin-{batch}-{case.id}-{turn}",
                                False if args.no_fast_lane else None))
                print(f"  已回答 {case.id}#{turn} ({rows[-1]['seconds']} 秒)")
    if not rows:
        print("没有可运行的题目。")
        return 2

    report: Dict[str, Any] = {"ts": datetime.now().isoformat(timespec="seconds"), "commit": commit,
                              "source": args.source or None, "graded": not args.record_only}
    if args.record_only:
        report["results"] = rows
        print(f"已采集 {len(rows)} 条回答, 未判分: {_write(report, results_dir)}")
        return 1 if any(row["error"] for row in rows) else 0

    rows = [judge(cases[row["case_id"]], row) for row in rows]
    summary = summarize(rows)
    report.update(summary=summary, results=rows)
    print()
    for row in rows:
        mark = "✓" if row["status"] == fin_grader.CORRECT else "✗"
        print(f"  {mark} {row['case_id']:24s} {row['status']:13s} {', '.join(row['reasons'])}"
              + ("  [已知问题]" if row["known_issue"] else ""))
    print(f"\n== 答对 {summary['correct']}/{summary['graded']}"
          f", 已知问题 {summary['known_issues_correct']}/{summary['known_issues']} ==")
    print(f"报告: {_write(report, results_dir)}")
    return 0 if summary["correct"] == summary["graded"] else 1


if __name__ == "__main__":
    sys.exit(main())
