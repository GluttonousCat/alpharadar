# -*- encoding: utf-8 -*-
"""Replay evaluation over the golden set, and the comparison that gates a change.

Usage (from project root):
    python -m evals.run_replay run [--mode tools|full|live] [--repeat 3] [--judge] [--strict] [--only type,id]
    python -m evals.run_replay compare <baseline.json> <candidate.json>

A real model answers differently from one run to the next: one run per case is enough
to look at, but a gate decision should compare batches run with --repeat 3, where each
case's pass rate, provenance and tokens are taken over its runs.

run writes evals/results/replay_<batch>.json. compare lists the cases that got better,
worse or stayed the same and exits 1 when the candidate fails the gate:
  - hard-assertion pass rate is lower than the baseline's
  - number provenance drops by more than 2 percentage points
  - the median tokens per case (prompt + completion) rise by more than 15%
Runs made here are stored with their batch (agent.run.eval_batch_id, replay_of) when
the run store is up.
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from evals.scoring import hard_checks, median, provenance

RESULTS = Path(__file__).resolve().parent / "results"
GATE_PROVENANCE_DROP = 0.02
GATE_TOKEN_RISE = 0.15


def score_case(case: Dict[str, Any], result: Dict[str, Any], judge=None) -> Dict[str, Any]:
    ok, failures = hard_checks(case.get("expect") or {}, result["tools_called"], result["answer"])
    if result.get("error"):
        ok = False
        failures.append(f"运行错误: {result['error']}"[:300])
    row = {
        "id": case["id"], "type": case.get("type"), "question": case["question"],
        "run_id": result["run_id"], "mode": result["mode"],
        "hard_ok": ok, "failures": failures,
        "provenance": provenance(result["answer"], result["tool_outputs"]),
        "efficiency": result["efficiency"],
        "tokens": (result["efficiency"].get("prompt_tokens") or 0) + (result["efficiency"].get("completion_tokens") or 0),
        "tools_called": result["tools_called"],
        "partial_live": result.get("partial_live", False), "unrecorded": result.get("unrecorded", []),
        "drift": result.get("drift", False),
        "answer": result["answer"],
    }
    if judge is not None and result["answer"]:
        row["judge"] = judge(case["id"], case["question"], result["answer"], result["tool_outputs"])
    return row


def summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    rates = [r["provenance"]["rate"] for r in rows if r["provenance"]["rate"] is not None]
    numbers = sum(r["provenance"]["numbers"] for r in rows)
    supported = sum(r["provenance"]["supported"] for r in rows)
    judged = [r["judge"]["mean"] for r in rows if isinstance(r.get("judge"), dict) and "mean" in r["judge"]]
    by_type: Dict[str, Dict[str, int]] = {}
    for r in rows:
        stat = by_type.setdefault(str(r["type"]), {"cases": 0, "hard_ok": 0})
        stat["cases"] += 1
        stat["hard_ok"] += int(r["hard_ok"])
    return {
        "cases": len(rows),
        # the share of passing runs, averaged over cases (a case run once counts 1 or 0)
        "hard_pass_rate": round(sum(r.get("hard_pass", float(r["hard_ok"])) for r in rows) / len(rows), 4)
        if rows else None,
        "provenance_rate": round(supported / numbers, 4) if numbers else None,
        "provenance_case_mean": round(sum(rates) / len(rates), 4) if rates else None,
        "judge_mean": round(sum(judged) / len(judged), 3) if judged else None,
        "judged": len(judged),
        "tokens_median": median([r["tokens"] for r in rows]),
        "rounds_median": median([r["efficiency"].get("rounds") for r in rows]),
        "tool_calls_median": median([r["efficiency"].get("tool_calls") for r in rows]),
        "latency_ms_p50": median([r["efficiency"].get("total_ms") for r in rows]),
        "latency_ms_p95": _p95([r["efficiency"].get("total_ms") for r in rows]),
        "tool_failure_rate": _ratio(sum(r["efficiency"].get("tool_failures") or 0 for r in rows),
                                    sum(r["efficiency"].get("tool_calls") or 0 for r in rows)),
        "partial_live": sum(1 for r in rows if r["partial_live"]),
        "drift": sum(1 for r in rows if r["drift"]),
        "by_type": by_type,
    }


def _ratio(part: float, whole: float) -> Optional[float]:
    return round(part / whole, 4) if whole else None


def _p95(values: List[Optional[float]]) -> Optional[float]:
    values = sorted(v for v in values if v is not None)
    return values[min(len(values) - 1, int(round(0.95 * (len(values) - 1))))] if values else None


def compare(baseline: Dict[str, Any], candidate: Dict[str, Any]) -> Dict[str, Any]:
    """Per-case changes and the gate verdict of candidate against baseline."""
    before = {r["id"]: r for r in baseline["results"]}
    changes = {"better": [], "worse": [], "same": [], "new": []}
    for row in candidate["results"]:
        old = before.get(row["id"])
        if old is None:
            changes["new"].append(row["id"])
            continue
        delta = _case_delta(old, row)
        changes["better" if delta > 0 else "worse" if delta < 0 else "same"].append(row["id"])
    a, b = baseline["summary"], candidate["summary"]
    reasons = []
    if a["hard_pass_rate"] is not None and b["hard_pass_rate"] is not None and b["hard_pass_rate"] < a["hard_pass_rate"]:
        reasons.append(f"硬断言通过率下降 {a['hard_pass_rate']:.1%} → {b['hard_pass_rate']:.1%}")
    if a["provenance_rate"] is not None and b["provenance_rate"] is not None \
            and b["provenance_rate"] < a["provenance_rate"] - GATE_PROVENANCE_DROP:
        reasons.append(f"数字溯源率下降超过 2 个百分点 {a['provenance_rate']:.1%} → {b['provenance_rate']:.1%}")
    if a["tokens_median"] and b["tokens_median"] and b["tokens_median"] > a["tokens_median"] * (1 + GATE_TOKEN_RISE):
        reasons.append(f"token 中位数上涨超过 15% {a['tokens_median']:.0f} → {b['tokens_median']:.0f}")
    notes = []
    if baseline.get("repeat", 1) != candidate.get("repeat", 1):
        notes.append(f"两批每条用例的次数不同 ({baseline.get('repeat', 1)} 对 {candidate.get('repeat', 1)})")
    if min(baseline.get("repeat", 1), candidate.get("repeat", 1)) < 3:
        notes.append("单次运行波动较大，门禁结论请用 --repeat 3 的两批")
    return {"pass": not reasons, "reasons": reasons, "changes": changes, "notes": notes}


def _case_delta(old: Dict[str, Any], new: Dict[str, Any]) -> float:
    old_pass = old.get("hard_pass", float(old["hard_ok"]))
    new_pass = new.get("hard_pass", float(new["hard_ok"]))
    if abs(new_pass - old_pass) >= 0.34:      # more than one run in three: a single flip is noise
        return new_pass - old_pass
    old_judge = (old.get("judge") or {}).get("mean")
    new_judge = (new.get("judge") or {}).get("mean")
    if old_judge is not None and new_judge is not None and abs(new_judge - old_judge) >= 0.5:
        return new_judge - old_judge
    old_rate, new_rate = old["provenance"]["rate"], new["provenance"]["rate"]
    if old_rate is not None and new_rate is not None and abs(new_rate - old_rate) >= 0.1:
        return new_rate - old_rate
    return 0


def merge_repeats(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """One case answered several times -> one row: hard_pass is the share of passing runs
    (hard_ok when at least half pass), provenance pools the figures of all runs, tokens and
    efficiency are medians, the first run supplies the answer and its judge score."""
    if len(rows) == 1:
        return {**rows[0], "hard_pass": 1.0 if rows[0]["hard_ok"] else 0.0, "runs": 1}
    first = rows[0]
    passed = sum(r["hard_ok"] for r in rows) / len(rows)
    numbers = sum(r["provenance"]["numbers"] for r in rows)
    supported = sum(r["provenance"]["supported"] for r in rows)
    efficiency = {key: median([r["efficiency"].get(key) for r in rows])
                  for key in ("rounds", "llm_calls", "tool_calls", "tool_failures", "prompt_tokens",
                              "completion_tokens", "total_ms")}
    failures = sorted({f for r in rows for f in r["failures"]})
    return {
        **first, "runs": len(rows), "run_ids": [r["run_id"] for r in rows],
        "hard_pass": round(passed, 4), "hard_ok": passed >= 0.5, "failures": failures,
        "provenance": {"numbers": numbers, "supported": supported,
                       "rate": round(supported / numbers, 4) if numbers else None,
                       "unsupported": first["provenance"]["unsupported"]},
        "tokens": median([r["tokens"] for r in rows]),
        "efficiency": efficiency,
        "partial_live": any(r["partial_live"] for r in rows),
        "drift": any(r["drift"] for r in rows),
    }


def run_batch(cases: List[Dict[str, Any]], mode: str, judge=None, strict: bool = False,
              batch: Optional[str] = None, log=print, repeat: int = 1) -> Dict[str, Any]:
    from evals.replay import run_case
    batch = batch or f"{mode}-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"
    repeat = max(1, int(repeat))
    rows = []
    for case in cases:
        tags = {"eval_batch_id": batch}
        if case.get("source_run_id"):
            tags["replay_of"] = case["source_run_id"]
        runs = []
        for attempt in range(repeat):
            result = run_case(case, mode=mode, strict=strict, tags=tags)
            runs.append(score_case(case, result, judge if attempt == 0 else None))
        row = merge_repeats(runs)
        rows.append(row)
        mark = "✓" if row["hard_ok"] else "✗"
        rate = row["provenance"]["rate"]
        log(f"  {mark} {case['id']:<28} tools={len(row['tools_called'])} tokens={row['tokens']} "
            f"溯源={'-' if rate is None else f'{rate:.0%}'}"
            + (f" 通过 {row['hard_pass']:.0%}" if repeat > 1 else "")
            + (" (部分实时)" if row["partial_live"] else "") + (" (录制不足)" if row["drift"] else ""))
        for failure in row["failures"]:
            log(f"      - {failure}")
    report = {"batch": batch, "mode": mode, "strict": strict, "repeat": repeat,
              "ts": datetime.now().isoformat(timespec="seconds"),
              "summary": summarize(rows), "results": rows}
    if judge is not None:
        report["judge"] = {"model": judge.cfg["model"], "spent_this_run_yuan": round(judge.spent_this_run, 3),
                           "spent_this_month_yuan": round(judge.spent(), 3), "budget_yuan": judge.cfg["budget"]}
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="金标集回放评测")
    sub = parser.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run")
    run.add_argument("--mode", choices=("tools", "full", "live"), default="tools")
    run.add_argument("--judge", action="store_true", help="调用 qwen4-max 评审 (花钱, 受月度预算约束)")
    run.add_argument("--strict", action="store_true", help="录制里没有的工具调用直接报「无录制」, 不实时执行")
    run.add_argument("--repeat", type=int, default=1, help="每条用例跑几次 (门禁用 3)")
    run.add_argument("--only", default="")
    cmp_ = sub.add_parser("compare")
    cmp_.add_argument("baseline")
    cmp_.add_argument("candidate")
    args = parser.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

    if args.cmd == "compare":
        result = compare(json.loads(Path(args.baseline).read_text(encoding="utf-8")),
                         json.loads(Path(args.candidate).read_text(encoding="utf-8")))
        for kind in ("worse", "better", "new"):
            if result["changes"][kind]:
                print(f"{kind}: {', '.join(result['changes'][kind])}")
        print(f"same: {len(result['changes']['same'])}")
        for note in result["notes"]:
            print(f"注意: {note}")
        print("门禁: 通过" if result["pass"] else "门禁: 不通过\n  " + "\n  ".join(result["reasons"]))
        return 0 if result["pass"] else 1

    from core.config import get_config
    get_config()
    from tools.agent_runs import flush_run_store, prepare_run_store
    try:
        prepare_run_store()
    except Exception as error:  # noqa: BLE001 the evaluation still runs, unrecorded
        print(f"运行记录不可用, 本批不入库: {error}")
    from evals.golden import load_cases
    cases = load_cases(only=args.only)
    if not cases:
        print("evals/golden 里没有用例。先用 python -m evals.golden record --cases 录制。")
        return 1
    judge = None
    if args.judge:
        from evals.judge import Judge
        judge = Judge()
    print(f"== 回放评测: {len(cases)} 条 × {args.repeat} 次, 模式 {args.mode}{' (strict)' if args.strict else ''} ==")
    report = run_batch(cases, args.mode, judge, args.strict, repeat=args.repeat)
    flush_run_store(30)
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / f"replay_{report['batch']}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    s = report["summary"]
    print(f"\n硬断言 {s['hard_pass_rate']} · 数字溯源 {s['provenance_rate']} · 评审均分 {s['judge_mean']} "
          f"· token 中位数 {s['tokens_median']} · 时延 p50/p95 {s['latency_ms_p50']}/{s['latency_ms_p95']} ms"
          f" · 部分实时 {s['partial_live']} · 录制不足 {s['drift']}")
    if judge is not None:
        print(f"评审花费: 本次 {judge.spent_this_run:.2f} 元, 本月 {judge.spent():.2f} / {judge.cfg['budget']:.0f} 元")
    print(f"报告: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
