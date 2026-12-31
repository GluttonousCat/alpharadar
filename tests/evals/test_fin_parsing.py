"""Parsing helpers of the financial grader: they read, they do not judge."""
from datetime import date, datetime
from decimal import Decimal

import pytest

from evals.fin_grader import Fact, companies, figures, periods, split_clauses, table_facts


def test_clauses_keep_numbers_and_table_rows_whole():
    text = "## 结论：**茅台**更高，高 13.64 个百分点。\n- 营收 1,688.38 亿元；净利 823.20 亿元\n| 茅台 | 91.18%，高 |\n|---|---|\n"
    assert split_clauses(text) == [
        "结论：茅台更高", "高 13.64 个百分点", "营收 1,688.38 亿元", "净利 823.20 亿元", "| 茅台 | 91.18%，高 |"]
    assert split_clauses("") == []


@pytest.mark.parametrize("text, expected", [
    ("毛利率 91.18%", [(91.18, "%", 2)]),
    ("相差约14个百分点", [(14.0, "pp", 0)]),
    ("差 13.6pct，或 13.6 百分点", [(13.6, "pp", 1), (13.6, "pp", 1)]),
    ("营收 1,688.38 亿元", [(1688.38, "亿元", 2)]),
    ("168,838,102,514.79元", [(168838102514.79, "元", 2)]),
    ("净利润 -885.56 亿", [(-885.56, "亿元", 2)]),
    ("净利润 −885.56亿元，－8,855,647 万元", [(-885.56, "亿元", 2), (-8855647.0, "万元", 0)]),
    ("从91%-92%回落", [(91.0, "%", 0), (92.0, "%", 0)]),
    ("91.18％", [(91.18, "%", 2)]),
    ("end_date: 2025-12-31 | grossprofit_margin: 91.18", [(91.18, "", 2)]),
])
def test_figures(text, expected):
    assert [(f.value, f.unit, f.decimals) for f in figures(text)] == expected


@pytest.mark.parametrize("text", [
    "贵州茅台（600519）2025年年报", "600519.SH 2025Q1", "| 报告期 | 2023 | 2024 | 2025 |", "20251231",
    "最近3年、前3季度、第2名", "1. 茅台\n2、五粮液", "截至2026年10月31日", "2023-2025年三年间"])
def test_dates_codes_and_counts_are_not_figures(text):
    assert figures(text) == []


def test_figure_position_points_into_the_original_text():
    text = "2025年年报 茅台 91.18%"
    found = figures(text)[0]
    assert text[found.start:].startswith(found.text) and found.text == "91.18%"


@pytest.mark.parametrize("text, expected", [
    ("2025年年报", ["2025-12-31"]), ("2025年报", ["2025-12-31"]), ("2025 年度", ["2025-12-31"]),
    ("2025年", ["2025-12-31"]), ("2025-12-31", ["2025-12-31"]), ("2025年12月31日", ["2025-12-31"]),
    ("20250331", ["2025-03-31"]), ("2025年一季报", ["2025-03-31"]), ("2025年第一季度", ["2025-03-31"]),
    ("2025Q1", ["2025-03-31"]), ("2025年中报", ["2025-06-30"]), ("2025年半年报", ["2025-06-30"]),
    ("2026 年三季报", ["2026-09-30"]), ("2026年前三季度", ["2026-09-30"]),
    ("2023到2025年", ["2023-12-31", "2025-12-31"]), ("| 2024 | 2025 |", ["2024-12-31", "2025-12-31"]),
    ("2026年10月31日披露", []), ("营收2025亿元", []), ("", [])])
def test_periods(text, expected):
    assert periods(text) == expected


def test_companies_follow_the_text_and_accept_short_names():
    aliases = {"贵州茅台": "贵州茅台", "茅台": "贵州茅台", "五粮液": "五粮液"}
    assert companies("五粮液低于茅台，贵州茅台更高", aliases) == ["五粮液", "贵州茅台"]
    assert companies("没有提到", aliases) == [] and companies("茅台", {}) == []


def test_table_facts_read_every_shape_the_agent_returns():
    tables = [
        {"args": {}, "sql": None, "data": [
            {"stock_name": "贵州茅台", "end_date": "2025-12-31", "grossprofit_margin": 91.1796,
             "revenue": Decimal("168838102514.79"), "n_income_attr_p": None, "note": 3}]},
        {"args": {}, "sql": None, "data": [
            {"name": "五粮液", "end_date": date(2025, 12, 31), "毛利率": "77.5418", "营收(亿元)": 405.29}]},
        {"args": {"metrics": ["毛利率", "营收"]}, "data": [
            {"stock_name": "五粮液", "end_date": datetime(2025, 3, 31), "value": 1.5}],
         "sql": "SELECT s.name AS stock_name, f.grossprofit_margin AS value FROM fin.income i"},
    ]
    assert table_facts(tables) == [
        Fact("贵州茅台", "2025-12-31", "gross_margin", 91.1796, "%"),
        Fact("贵州茅台", "2025-12-31", "revenue", 168838102514.79, "元"),
        Fact("五粮液", "2025-12-31", "gross_margin", 77.5418, "%"),
        Fact("五粮液", "2025-12-31", "revenue", 405.29, "亿元"),
        Fact("五粮液", "2025-03-31", "gross_margin", 1.5, "%")]


def test_a_value_column_is_named_only_when_the_metric_is_certain():
    row = {"stock_name": "五粮液", "end_date": "20251231", "value": 77.5}
    one = table_facts([{"args": {"metrics": ["毛利率"]}, "data": [row], "sql": None}])
    several = table_facts([{"args": {"metrics": ["毛利率", "营收"]}, "data": [row], "sql": None}])
    assert (one[0].metric, one[0].unit) == ("gross_margin", "%")
    assert (several[0].metric, several[0].unit) == (None, "")


def test_rows_without_company_period_or_number_give_no_fact():
    rows = [{"end_date": "2025-12-31", "revenue": 1}, {"stock_name": "甲", "revenue": 1},
            {"stock_name": "甲", "end_date": "2025-12-31", "revenue": float("nan")}]
    assert table_facts([{"data": rows}]) == [] and table_facts([]) == []
