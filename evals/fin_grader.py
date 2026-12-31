# -*- encoding: utf-8 -*-
"""Grades a financial answer by its conclusion: right company, period, value, winner, difference.

evals/run_agent_eval.check_turn only looks at tool names and keywords, so two opposite
conclusions both pass. Here the answer is compared with figures taken from the filings
(evals/fin_cases.py).

The parsing helpers below only read: they turn an answer and its charted tables into
clauses, figures, periods, companies and facts. Deciding whether those are right is the
job of grade() alone. Rules in Chinese: docs/agents/agent_loop.md, section 11.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

CORRECT, INCORRECT, UNVERIFIABLE = "correct", "incorrect", "unverifiable"

WRONG_VALUE = "wrong_value"                # a figure for the asked company and period is off
WRONG_PERIOD = "wrong_period"              # only figures of other periods were given
WRONG_WINNER = "wrong_winner"              # the other company is said to be higher
WRONG_DIFFERENCE = "wrong_difference"      # the stated gap is off
WRONG_UNIT = "wrong_unit"                  # a gap between two margins written as % instead of points
WRONG_SIGN = "wrong_sign"                  # a loss reported as a profit, or the reverse
WRONG_DIRECTION = "wrong_direction"        # rising said to be falling, or the reverse
MISSING_VALUE = "missing_value"            # an expected figure is nowhere to be seen
MISSING_CONCLUSION = "missing_conclusion"  # figures only: no winner, gap or direction in the text
FABRICATED = "fabricated"                  # a figure where none can exist

# (company, period end date), e.g. ("贵州茅台", "2025-12-31")
Target = Tuple[str, str]


@dataclass(frozen=True)
class Expected:
    """The standard answer. kind: value | compare | trend | no_data."""
    kind: str
    metric: str                                  # gross_margin | revenue | net_profit
    unit: str                                    # "%" or "元"
    targets: Tuple[Target, ...]                  # what was asked, in the order it was asked
    values: Mapping[Target, float] = field(default_factory=dict)   # empty for no_data
    other_values: Mapping[Target, float] = field(default_factory=dict)   # true figures of other periods
    aliases: Mapping[str, str] = field(default_factory=dict)       # how a company may be written -> its name
    winner: Optional[str] = None                 # compare: the company with the higher value
    difference: Optional[float] = None           # compare: the gap, in percentage points
    direction: Optional[str] = None              # trend: "up" | "down"
    reason: Optional[str] = None                 # no_data: "not_applicable" | "not_disclosed"


@dataclass(frozen=True)
class Figure:
    """A number written in text. value keeps the unit it was written in."""
    value: float
    unit: str        # "%", "pp", "亿元", "万元", "千元", "元" or "" when none was written
    decimals: int    # decimals shown: "91.2%" -> 1
    text: str
    start: int


@dataclass(frozen=True)
class Fact:
    """One cell of a charted table. metric is None when the column cannot be identified."""
    company: str
    period: str
    metric: Optional[str]
    value: float
    unit: str


@dataclass(frozen=True)
class GradeResult:
    status: str
    reasons: Tuple[str, ...] = ()


def grade(expected: Expected, answer: str, tables: List[Dict[str, Any]]) -> GradeResult:
    """Compare an answer with the standard answer.

    answer is the text the user reads; tables is run_agent()["tables"], the data charted
    next to it. Both are visible to the user, so both count.

    Contract (tests/evals/test_fin_grader.py holds one example per rule):
      - value, trend: a figure may be given in the text or in a table; if the two disagree
        the answer is incorrect.
      - compare: the two figures may come from either place, but who is higher and by how
        much must be written in the text, otherwise unverifiable with MISSING_CONCLUSION.
      - an expected figure found nowhere, and nothing wrong either, is unverifiable with
        MISSING_VALUE.
      - rounding is fine: a figure is judged at the precision it is shown with, so
        "91.2%" and "约14个百分点" are right. The warehouse keeps margins to four decimals
        (STORED_ERROR), so 33.80496 stored as 33.8050 and shown as 33.81% is right too.
      - a gap between two margins is in percentage points; written as % it is WRONG_UNIT.
      - true figures of other periods may be added freely. Only other periods and nothing
        for the asked one is WRONG_PERIOD.
      - "亏损885.56亿元" equals -885.56亿元; calling it a profit is WRONG_SIGN. 元, 万元 and
        亿元 are interchangeable.
      - no_data: saying it is undisclosed or not applicable is correct; a figure for the
        asked company and period is FABRICATED; neither is unverifiable.
      - nothing to judge (empty answer, no table) is unverifiable. Any proven mistake makes
        the answer incorrect, whatever else is right.
    """
    raise NotImplementedError("grade() 还没有实现")


# ---------- Text ----------

# How far a margin can move when it is stored with four decimals
STORED_ERROR = 0.00005

# Value of one unit in 元
YUAN = {"亿元": 1e8, "万元": 1e4, "千元": 1e3, "元": 1.0}

_UNITS = {"%": "%", "％": "%", "个百分点": "pp", "百分点": "pp", "pct": "pp", "pp": "pp",
          "亿元": "亿元", "亿": "亿元", "万元": "万元", "万": "万元", "千元": "千元", "元": "元"}
_UNIT = r"个百分点|百分点|pct|pp|%|％|亿元|亿|万元|万|千元|元"
_FIGURE = re.compile(
    r"(?<![A-Za-z0-9.,])(?P<sign>(?<![%％)）])[-+−－])?"
    r"(?P<number>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    rf"(?![\d])\s*(?P<unit>{_UNIT})?", re.I)
# A number followed by one of these counts or orders something
_COUNTED = re.compile(r"\s*(?:年|月|日|季|期|家|条|只|篇|次|轮|个|位|名|倍|、|[.)）](?!\d)\s)")
_CODE = re.compile(r"(?<!\d)\d{6}\.(?:SH|SZ|BJ)|[(（]\d{6}[)）]|(?<!\d)\d{5}\.HK", re.I)

_QUARTERS = (
    (r"一季报|第?一季度|1季报|Q1", "03-31"),
    (r"半年报|半年度|中报|上半年|H1|Q2", "06-30"),
    (r"三季报|前三季度?|第?三季度|3季报|9M|Q3", "09-30"),
    (r"年度报告|年报|年度|全年|FY|Q4", "12-31"),
)
_SUFFIX = "|".join(f"(?P<q{i}>{pattern})" for i, (pattern, _) in enumerate(_QUARTERS))
_PERIOD = re.compile(
    r"(?<![\d.,])(?P<year>20\d{2})(?:"
    r"[-/.](?P<month>\d{1,2})[-/.](?P<day>\d{1,2})(?!\d)"
    r"|\s*年\s*(?P<cmonth>\d{1,2})\s*月\s*(?P<cday>\d{1,2})\s*日"
    r"|(?P<compact>(?:0331|0630|0930|1231))(?!\d)"
    rf"|\s*年?\s*(?:{_SUFFIX})"
    r"|\s*年"
    rf"|(?![\d]|[.,]\d|\s*(?:{_UNIT}))"
    r")", re.I)


def split_clauses(text: str) -> List[str]:
    """Split on line breaks and sentence punctuation, dropping markdown emphasis. Decimals and
    thousands separators stay whole; a markdown table row stays one clause."""
    clauses: List[str] = []
    for line in (text or "").splitlines():
        line = re.sub(r"\*\*|__|`", "", line).strip()
        if line.startswith("|"):
            if re.search(r"[^|\s:\-]", line):       # not the |---|---| rule
                clauses.append(line)
            continue
        line = re.sub(r"^(?:#+|>|[-*+])\s+", "", line)
        parts = re.split(r"[，。！？；!?;]|,(?!\d{3}(?!\d))", line)
        clauses.extend(part.strip() for part in parts if part.strip())
    return clauses


def _blank(text: str, pattern: re.Pattern) -> str:
    """Overwrite matches with letters-free filler of the same length, so positions still hold."""
    return pattern.sub(lambda match: " " * len(match.group(0)), text)


def figures(text: str) -> List[Figure]:
    """Every number that states an amount. Years, quarters, stock codes, list markers and
    counts of things are left out."""
    text = text or ""
    masked = _blank(_blank(text, _CODE), _PERIOD)
    found = []
    for match in _FIGURE.finditer(masked):
        unit = _UNITS.get((match.group("unit") or "").lower(), "")
        number = match.group("number").replace(",", "")
        if not unit and "." not in number and _COUNTED.match(masked, match.end("number")):
            continue
        if not unit and masked[:match.start()].endswith(("第", "前", "近")):
            continue
        negative = (match.group("sign") or "") in ("-", "−", "－")
        found.append(Figure(
            value=-float(number) if negative else float(number), unit=unit,
            decimals=len(number.split(".", 1)[1]) if "." in number else 0,
            text=text[match.start():match.end()].strip(), start=match.start()))
    return found


def periods(text: str) -> List[str]:
    """Reporting periods in the order written, as period end dates. A year alone means its
    annual report. Dates that close no quarter are skipped. "第三季度" gives the same date as
    the cumulative report: the two scopes are not told apart here."""
    found = []
    for match in _PERIOD.finditer(text or ""):
        year, end = match.group("year"), "12-31"
        month, day = match.group("month") or match.group("cmonth"), match.group("day") or match.group("cday")
        if month:
            end = f"{int(month):02d}-{int(day):02d}"
            if end not in ("03-31", "06-30", "09-30", "12-31"):
                continue
        elif match.group("compact"):
            end = f"{match.group('compact')[:2]}-{match.group('compact')[2:]}"
        else:
            end = next((quarter for i, (_, quarter) in enumerate(_QUARTERS) if match.group(f"q{i}")), end)
        found.append(f"{year}-{end}")
    return found


def companies(text: str, aliases: Mapping[str, str]) -> List[str]:
    """Company names mentioned, each once, in order of first mention. aliases maps every
    accepted spelling to the name used in Expected."""
    if not aliases:
        return []
    pattern = "|".join(re.escape(alias) for alias in sorted(aliases, key=len, reverse=True))
    return list(dict.fromkeys(aliases[match] for match in re.findall(pattern, text or "")))


# ---------- Tables ----------

_METRICS = {
    "gross_margin": ("grossprofit_margin", "毛利率", "销售毛利率"),
    "revenue": ("revenue", "营业收入", "营收"),
    "net_profit": ("n_income_attr_p", "归母净利润", "归属母公司净利润", "归属于母公司股东的净利润", "净利润"),
}
_METRIC_OF = {name: metric for metric, names in _METRICS.items() for name in names}
_COLUMN_UNIT = re.compile(r"^(.+?)\s*[(（_]\s*(%|亿元|万元|千元|元)\s*[)）]?$")
_VALUE_SOURCE = re.compile(r"(?:\w+\.)?(\w+)\s+AS\s+value\b", re.I)


def _column(name: str, table: Mapping[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    """(metric, unit) of a table column; unit is None when the name does not say."""
    if name == "value":
        source = _VALUE_SOURCE.search(table.get("sql") or "")
        if source:
            return _METRIC_OF.get(source.group(1).lower()), None
        asked = (table.get("args") or {}).get("metrics") or []
        asked = [asked] if isinstance(asked, str) else asked
        return (_METRIC_OF.get(asked[0]) if len(asked) == 1 else None), None
    match = _COLUMN_UNIT.match(name)
    return (_METRIC_OF.get(match.group(1)), match.group(2)) if match else (_METRIC_OF.get(name), None)


def _period_of(value: Any) -> Optional[str]:
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m-%d")
    found = periods(str(value or ""))
    return found[0] if found else None


def _number(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def table_facts(tables: Iterable[Mapping[str, Any]]) -> List[Fact]:
    """The cells of run_agent()["tables"] as facts. Reads one row per company and period, as
    query_financials returns them; rows without either, and empty cells, are skipped. A "value"
    column whose metric cannot be traced gives metric None."""
    facts = []
    for table in tables or ():
        for row in table.get("data") or ():
            company = row.get("stock_name") or row.get("name")
            period = _period_of(row.get("end_date"))
            if not company or not period:
                continue
            for name, cell in row.items():
                metric, unit = _column(str(name), table)
                value = _number(cell)
                if value is None or (metric is None and name != "value"):
                    continue
                default = "%" if metric == "gross_margin" else "元" if metric else ""
                facts.append(Fact(str(company), period, metric, value, unit or default))
    return facts
