# -*- encoding: utf-8 -*-
"""
Agent run records in PG: list the newest runs, print one run's span tree, or record one question.

Usage (from project root):
    python -m workflows.diagnostics.agent_runs                     # newest 20 runs with totals
    python -m workflows.diagnostics.agent_runs --run <run_id>      # that run's span tree
    python -m workflows.diagnostics.agent_runs --ask "中际旭创2025年报净利润多少？"
                                                                   # prepare the store, run one question, print its tree
"""
from __future__ import annotations

import argparse
import sys
from typing import Any, Dict, List


def _tree(spans: List[Dict[str, Any]]) -> None:
    children: Dict[Any, List[Dict[str, Any]]] = {}
    for span in spans:
        children.setdefault(span["parent_id"], []).append(span)

    def show(parent, depth):
        for span in children.get(parent, []):
            attrs = span["attrs"] or {}
            extra = [f"{k}={attrs[k]}" for k in ("model", "prompt_tokens", "completion_tokens",
                                                   "cached_tokens", "first_token_ms", "path", "domain",
                                                   "error_type", "error") if attrs.get(k) not in (None, "")]
            mark = "✗" if span["status"] != "ok" else "·"
            print(f"{'  ' * depth}{mark} {span['kind']:<13} {span['name']:<24} {span['duration_ms']:>7} ms  "
                  + " ".join(extra)[:200])
            show(span["span_id"], depth + 1)

    show(None, 0)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", help="打印该运行的 span 树")
    parser.add_argument("--ask", help="记录并运行一个问题（会真实调用模型与工具）")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    from core.config import get_config
    get_config()        # loads .env first: without it the PG settings fall back to 127.0.0.1
    from tools.agent_runs import flush_run_store, latest_runs, prepare_run_store, run_spans

    if args.ask:
        from harness.loop import run_agent
        prepare_run_store()
        result = run_agent(args.ask, session_id="cli-agent-runs")
        flush_run_store(15)
        print(f"--- answer:\n{result['answer'][:800]}\n")
        args.run = str(latest_runs(1)[0]["run_id"])

    if args.run:
        _tree(run_spans(args.run))
        return 0

    for row in latest_runs(args.limit):
        print(f"{row['created_at']:%m-%d %H:%M} {row['status']:<11} {row['outcome'] or '':<13} "
              f"{row['path'] or '':<8} r={row['rounds']} llm={row['llm_calls']} "
              f"tools={row['tool_calls']}/{row['tool_failures']}✗ tok={row['prompt_tokens']}+"
              f"{row['completion_tokens']} {row['total_ms'] or 0:>6}ms  {row['input_text'][:30]!r}  {row['run_id']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
