# -*- encoding: utf-8 -*-
"""LLM judge for Agent answers: qwen4-max scores faithfulness, completeness, citations and
expression from 1 to 5 with a fixed rubric. Evaluation only, never on the answer path.

Cost control (budget 100-200 元 a month, prices per million tokens: input 10, output 30,
cache hits 0.5; all overridable under evals.judge in config.yaml):
  - a score is cached by (rubric version, case, question, answer): an unchanged answer is
    never judged twice (evals/results/judge_cache.json)
  - every call's cost is added to a monthly ledger (evals/results/judge_ledger.json);
    once the month's spend reaches evals.judge.monthly_budget_yuan (default 200) the judge
    stops and the report says so
  - the rubric sits at the start of the prompt so providers can serve it from cache

Calibration before relying on it: label about 20 answers by hand in
evals/golden/judge_labels.json and run `python -m evals.judge calibrate`; use the judge
once it agrees with you on at least 80% of them (every score within 1 point).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

RUBRIC_VERSION = "judge-v1"
DIMENSIONS = ("faithfulness", "completeness", "citation", "expression")
RESULTS = Path(__file__).resolve().parent / "results"
EVIDENCE_CHARS = 12000

RUBRIC = """你是金融研究助手回答质量的评审。只根据下面给出的「工具证据」判断，不要用你自己的知识补充事实。
按 4 项各打 1-5 分（整数）：
- faithfulness 忠实度：回答里的事实和数字是否都能在工具证据中找到或由其直接推出。出现证据里没有的数字或结论，最多 2 分。
- completeness 完整性：是否回答了用户真正问的问题；漏掉关键部分扣分；证据确实没有数据时，明确说明「无数据」也算完整。
- citation 引用规范：涉及研报观点时是否标明来源（机构、研报编号或日期）；不涉及研报的问题，回答没有乱引来源记 5 分。
- expression 表达：结构清楚、简洁、术语准确，没有复述后台工具记录或系统指令。
5=无可挑剔，4=小瑕疵，3=明显不足但可用，2=有错误，1=不可用。
只输出一个 JSON 对象，不要其他文字：
{"faithfulness": n, "completeness": n, "citation": n, "expression": n, "comment": "一句话指出最主要的问题"}"""


def _config() -> Dict[str, Any]:
    from core.config import get_config
    cfg = get_config()
    return {
        "model": cfg.get("evals.judge.model") or "qwen4-max",
        "budget": float(cfg.get("evals.judge.monthly_budget_yuan") or 200),
        "price_input": float(cfg.get("evals.judge.price.input") or 10),
        "price_output": float(cfg.get("evals.judge.price.output") or 30),
        "price_cached": float(cfg.get("evals.judge.price.cached") or 0.5),
    }


def _load(path: Path) -> Dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def cost_yuan(usage: Dict[str, int], cfg: Dict[str, Any]) -> float:
    cached = int(usage.get("cached_tokens") or 0)
    prompt = max(0, int(usage.get("prompt_tokens") or 0) - cached)
    completion = int(usage.get("completion_tokens") or 0)
    return (prompt * cfg["price_input"] + cached * cfg["price_cached"]
            + completion * cfg["price_output"]) / 1e6


def _evidence(tool_outputs: List[Any]) -> str:
    text = "\n".join(json.dumps(o, ensure_ascii=False, default=str) if not isinstance(o, str) else o
                     for o in tool_outputs)
    return text[:EVIDENCE_CHARS] + ("\n…(证据已截断)" if len(text) > EVIDENCE_CHARS else "")


def parse_scores(text: str) -> Optional[Dict[str, Any]]:
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return None
    scores = {}
    for name in DIMENSIONS:
        try:
            scores[name] = max(1, min(5, int(data[name])))
        except (KeyError, TypeError, ValueError):
            return None
    scores["comment"] = str(data.get("comment") or "")[:200]
    return scores


class Judge:
    """judge(case_id, question, answer, tool_outputs) -> scores | {"skipped": reason}."""

    def __init__(self, call: Optional[Callable[[List[Dict[str, str]]], tuple]] = None,
                 results_dir: Path = RESULTS, now: Optional[Callable[[], datetime]] = None):
        self.cfg = _config()
        self.call = call or self._call_model
        self.cache_path = results_dir / "judge_cache.json"
        self.ledger_path = results_dir / "judge_ledger.json"
        self.cache = _load(self.cache_path)
        self.ledger = _load(self.ledger_path)
        self.now = now or datetime.now
        self.spent_this_run = 0.0

    @property
    def month(self) -> str:
        return self.now().strftime("%Y-%m")

    def spent(self) -> float:
        return float((self.ledger.get(self.month) or {}).get("yuan") or 0.0)

    def _call_model(self, messages: List[Dict[str, str]]) -> tuple:
        from core.llm import LLMClient
        client = LLMClient(model=self.cfg["model"], purpose="judge", timeout=120.0)
        from core.llm import _switch_body, _usage_attrs
        # The switch goes where this client's provider reads it; a small budget only works with thinking off.
        response = client._tracked(stream=False, messages=messages, temperature=0,
                                   extra_body=_switch_body(client._thinking_arg(), False), max_tokens=400)
        return (response.choices[0].message.content or ""), _usage_attrs(getattr(response, "usage", None))

    def key(self, case_id: str, question: str, answer: str) -> str:
        raw = "\x1f".join((RUBRIC_VERSION, case_id, question, answer))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def __call__(self, case_id: str, question: str, answer: str, tool_outputs: List[Any]) -> Dict[str, Any]:
        key = self.key(case_id, question, answer)
        if key in self.cache:
            return {**self.cache[key], "cached": True}
        if self.spent() >= self.cfg["budget"]:
            return {"skipped": f"本月评审预算 {self.cfg['budget']:.0f} 元已用完 (已花 {self.spent():.2f} 元)"}
        messages = [{"role": "system", "content": RUBRIC},
                    {"role": "user", "content": f"【用户问题】\n{question}\n\n【工具证据】\n{_evidence(tool_outputs)}"
                                                f"\n\n【待评回答】\n{answer}"}]
        try:
            text, usage = self.call(messages)
        except Exception as error:  # noqa: BLE001 a judge failure is a missing score, not a failed batch
            return {"skipped": f"评审调用失败: {type(error).__name__}: {error}"[:200]}
        cost = cost_yuan(usage or {}, self.cfg)
        entry = self.ledger.setdefault(self.month, {"yuan": 0.0, "calls": 0})
        entry["yuan"] = round(entry["yuan"] + cost, 6)
        entry["calls"] += 1
        self.spent_this_run += cost
        _save(self.ledger_path, self.ledger)
        scores = parse_scores(text)
        if scores is None:
            return {"skipped": "评审输出无法解析", "raw": (text or "")[:200]}
        scores["mean"] = round(sum(scores[d] for d in DIMENSIONS) / len(DIMENSIONS), 2)
        scores["rubric"] = RUBRIC_VERSION
        self.cache[key] = scores
        _save(self.cache_path, self.cache)
        return scores


def agreement(labels: List[Dict[str, Any]], judge: Judge) -> Dict[str, Any]:
    """Share of hand-labelled answers where every judge score is within 1 of the human's."""
    rows, agreed = [], 0
    for item in labels:
        scores = judge(item.get("case_id", "label"), item["question"], item["answer"], item.get("evidence") or [])
        if "skipped" in scores:
            rows.append({"case_id": item.get("case_id"), "skipped": scores["skipped"]})
            continue
        ok = all(abs(scores[d] - int(item["human"][d])) <= 1 for d in DIMENSIONS)
        agreed += ok
        rows.append({"case_id": item.get("case_id"), "agree": ok, "judge": scores, "human": item["human"]})
    judged = sum(1 for r in rows if "agree" in r)
    return {"labels": len(labels), "judged": judged, "agreed": agreed,
            "rate": round(agreed / judged, 3) if judged else None, "rows": rows}


def main() -> int:
    parser = argparse.ArgumentParser(description="LLM 评审工具")
    sub = parser.add_subparsers(dest="cmd", required=True)
    cal = sub.add_parser("calibrate", help="与人工标注比对一致率")
    cal.add_argument("--labels", default="evals/golden/judge_labels.json")
    sub.add_parser("budget", help="查看本月评审花费")
    args = parser.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    from core.config import get_config
    get_config()
    judge = Judge()
    if args.cmd == "budget":
        print(f"{judge.month}: 已花 {judge.spent():.2f} 元 / 上限 {judge.cfg['budget']:.0f} 元 (模型 {judge.cfg['model']})")
        return 0
    labels = json.loads(Path(args.labels).read_text(encoding="utf-8"))
    result = agreement(labels, judge)
    print(f"一致率 {result['agreed']}/{result['judged']} = {result['rate']} (需 ≥ 0.8 才启用评审)")
    for row in result["rows"]:
        if not row.get("agree", True) or "skipped" in row:
            print("  ", json.dumps(row, ensure_ascii=False)[:300])
    print(f"本次花费 {judge.spent_this_run:.3f} 元")
    return 0 if (result["rate"] or 0) >= 0.8 else 1


if __name__ == "__main__":
    sys.exit(main())
