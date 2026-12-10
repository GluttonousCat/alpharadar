# -*- encoding: utf-8 -*-
"""Scores that need no model: hard assertions and number provenance.

Number provenance answers "did the numbers in the answer come from the tools?" — the
prompt's rule that every figure must come from a tool result. Each number in the answer
(years, small counts and list markers left out) is looked for in the run's tool outputs,
allowing the unit changes an answer makes (元 → 亿/万, ratio → %) and the rounding it
shows. A figure the model derived itself (a growth rate it computed) counts as
unsupported, so the rate is for comparing two batches, not a grade on its own.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

# A number in prose: 1,234.5 / -3.2 / 98; ASCII letters or digits right before it make it
# part of a name (Q4, H1, 600519.SH), Chinese characters do not (净利润98亿).
_ANSWER_NUMBER = re.compile(
    r"(?<![A-Za-z0-9.])([-+−]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|[-+−]?\d+(?:\.\d+)?)\s*(%|％|亿|万|倍|元|pct|个百分点)?")
_SOURCE_NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
# value shown in the answer = source value / scale
_SCALES = (1.0, 1e4, 1e8, 1e-2, 1e2, 1e-4, 1e12)


def _decimals(text: str) -> int:
    return len(text.split(".", 1)[1]) if "." in text else 0


def answer_numbers(answer: str) -> List[Tuple[float, int, str]]:
    """(value, decimals shown, unit) of every figure worth checking in an answer."""
    found = []
    for match in _ANSWER_NUMBER.finditer(answer or ""):
        raw, unit = match.group(1), match.group(2) or ""
        clean = raw.replace(",", "").replace("−", "-").lstrip("+")
        try:
            value = float(clean)
        except ValueError:
            continue
        decimals = _decimals(clean)
        tail = answer[match.end():match.end() + 1]
        if not unit and decimals == 0:
            if abs(value) <= 12:                       # counts, quarters, months, list markers
                continue
            if 1990 <= value <= 2100 and tail in ("年", "", " ", "-", "/", "Q", "q", "H", "）", ")"):
                continue                               # a year
        if tail in ("月", "日", "季", "期", "条", "家", "只", "篇", "次", "轮"):
            continue                                   # dates and counts of things
        found.append((value, decimals, unit))
    return found


def source_numbers(outputs: Iterable[Any]) -> Set[float]:
    """Every number that appears in the tool outputs."""
    values: Set[float] = set()
    for output in outputs:
        text = output if isinstance(output, str) else json.dumps(output, ensure_ascii=False, default=str)
        for raw in _SOURCE_NUMBER.findall(text):
            try:
                values.add(float(raw))
            except ValueError:
                pass
    return values


def _supported(value: float, decimals: int, sources: Set[float]) -> bool:
    tolerance = 0.5 * 10 ** -decimals + 1e-9
    for source in sources:
        for scale in _SCALES:
            if abs(abs(source / scale) - abs(value)) <= tolerance:
                return True
    return False


def provenance(answer: str, tool_outputs: Iterable[Any]) -> Dict[str, Any]:
    """{numbers, supported, rate, unsupported[:10]}; rate is None when the answer has no figures."""
    figures = answer_numbers(answer)
    sources = source_numbers(tool_outputs)
    missing = [f"{value:g}{unit}" for value, decimals, unit in figures
               if not _supported(value, decimals, sources)]
    count = len(figures)
    return {"numbers": count, "supported": count - len(missing),
            "rate": round((count - len(missing)) / count, 4) if count else None,
            "unsupported": missing[:10]}


def hard_checks(expect: Dict[str, Any], tools_called: List[str], answer: str) -> Tuple[bool, List[str]]:
    """The keyword and tool assertions of evals/agent_cases.py, plus must_cite (report ids
    the answer has to cite)."""
    from evals.run_agent_eval import check_turn
    ok, failures = check_turn(expect, [{"tool": name} for name in tools_called], answer)
    missing = [str(ref) for ref in expect.get("must_cite") or () if str(ref) not in answer]
    if missing:
        failures.append(f"未引用必需研报 {missing}")
    return not failures, failures


def median(values: List[float]) -> Optional[float]:
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2
