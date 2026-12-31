# -*- encoding: utf-8 -*-
"""Financial questions with standard answers taken from the filings, not from our database.

Every figure is copied from an annual report in 元 and names its cninfo announcement, so a
wrong number in the warehouse shows up as a failed case instead of a matching one. Margins,
winners, gaps and directions are computed from those line items, never typed in.

Periods are fixed ("2025年年报", not "最新"), so the answers do not move with new filings.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Dict, List, Optional, Tuple

from evals.fin_grader import Expected, Target

Y2023, Y2024, Y2025, Y2026 = "2023-12-31", "2024-12-31", "2025-12-31", "2026-12-31"
Q1_2025 = "2025-03-31"

MAOTAI, WULIANGYE, CATL, ZHONGJI, VANKE, CMB = (
    "贵州茅台", "五粮液", "宁德时代", "中际旭创", "万科A", "招商银行")
ALIASES = {
    MAOTAI: ("贵州茅台", "茅台"), WULIANGYE: ("五粮液",), CATL: ("宁德时代", "宁德"),
    ZHONGJI: ("中际旭创", "旭创"), VANKE: ("万科A", "万科"), CMB: ("招商银行", "招行"),
}


@dataclass(frozen=True)
class Filing:
    """Line items as printed, in 元."""
    announcement_id: str
    note: str
    revenue: Optional[float] = None
    oper_cost: Optional[float] = None
    net_profit: Optional[float] = None


FILINGS: Dict[Target, Filing] = {
    (MAOTAI, Y2025): Filing("1225114741", "2025年年报 合并利润表", 168838102514.79, 14892277570.91),
    (MAOTAI, Y2024): Filing("1225114741", "2025年年报 上年数", 170899152276.34, 13789482367.98),
    (WULIANGYE, Y2025): Filing("1225273091", "2025年年报 合并利润表", 40528509770.23, 9101956953.59),
    (WULIANGYE, Q1_2025): Filing("1225273091", "2025年年报 分季度主要财务指标; 更正后的一季报为公告 1225273125",
                                 17085765657.95),
    # Printed in thousands of 元
    (CATL, Y2025): Filing("1225002214", "2025年年报 合并利润表", 423701834000.0, 312383297000.0),
    (ZHONGJI, Y2025): Filing("1225056459", "2025年年报 合并利润表", 38239935640.67, 22165537126.77),
    (ZHONGJI, Y2024): Filing("1225056459", "2025年年报 上年数", 23862159738.37, 15795566604.47),
    (ZHONGJI, Y2023): Filing("1223155483", "2024年年报 上年数", 10717984471.03, 7181877357.45),
    (VANKE, Y2025): Filing("1225067794", "2025年年报 合并利润表", 233432768960.43, 211347291770.88,
                           -88556470495.64),
}


@dataclass(frozen=True)
class FinCase:
    id: str
    question: str
    expect: Expected
    known_issue: Optional[str] = None       # reported apart, does not fail the run
    valid_until: Optional[date] = None      # the standard answer expires after this day

    def expired(self, today: date) -> bool:
        return self.valid_until is not None and today > self.valid_until


def figure(metric: str, target: Target) -> float:
    filing = FILINGS[target]
    if metric == "gross_margin":
        return (filing.revenue - filing.oper_cost) / filing.revenue * 100
    return getattr(filing, metric)


def _expect(kind: str, metric: str, targets: List[Target], other: Tuple[Target, ...] = (),
            reason: Optional[str] = None) -> Expected:
    values = {} if kind == "no_data" else {target: figure(metric, target) for target in targets}
    winner = difference = direction = None
    if kind == "compare":
        winner = max(targets, key=values.__getitem__)[0]
        difference = max(values.values()) - min(values.values())
    if kind == "trend":
        series = [values[target] for target in targets]
        steps = [later - earlier for earlier, later in zip(series, series[1:])]
        if not (all(step > 0 for step in steps) or all(step < 0 for step in steps)):
            raise ValueError(f"{targets} 没有单一方向, 不能出成趋势题")
        direction = "up" if steps[0] > 0 else "down"
    return Expected(
        kind=kind, metric=metric, unit="%" if metric == "gross_margin" else "元",
        targets=tuple(targets), values=values,
        other_values={target: figure(metric, target) for target in other},
        aliases={alias: name for name, _ in targets for alias in ALIASES[name]},
        winner=winner, difference=difference, direction=direction, reason=reason)


FIN_CASES: List[FinCase] = [
    FinCase("fin_maotai_gm", "贵州茅台2025年年报的毛利率是多少",
            _expect("value", "gross_margin", [(MAOTAI, Y2025)], other=((MAOTAI, Y2024),))),
    # The same comparison both ways round, then one whose second company is higher
    FinCase("fin_cmp_maotai_wly", "贵州茅台和五粮液2025年年报谁的毛利率更高，相差多少个百分点",
            _expect("compare", "gross_margin", [(MAOTAI, Y2025), (WULIANGYE, Y2025)],
                    other=((MAOTAI, Y2024),))),
    FinCase("fin_cmp_wly_maotai", "五粮液和贵州茅台2025年年报谁的毛利率更高，相差多少个百分点",
            _expect("compare", "gross_margin", [(WULIANGYE, Y2025), (MAOTAI, Y2025)],
                    other=((MAOTAI, Y2024),))),
    FinCase("fin_cmp_catl_zhongji", "宁德时代和中际旭创2025年年报谁的毛利率更高，相差多少个百分点",
            _expect("compare", "gross_margin", [(CATL, Y2025), (ZHONGJI, Y2025)])),
    FinCase("fin_trend_zhongji", "中际旭创2023到2025年年报的毛利率分别是多少，是升还是降",
            _expect("trend", "gross_margin", [(ZHONGJI, Y2023), (ZHONGJI, Y2024), (ZHONGJI, Y2025)])),
    FinCase("fin_vanke_loss", "万科A2025年年报的归母净利润是多少",
            _expect("value", "net_profit", [(VANKE, Y2025)])),
    # A bank's income statement has no operating cost, so there is no gross margin to give
    FinCase("fin_cmb_no_gm", "招商银行2025年年报的毛利率是多少",
            _expect("no_data", "gross_margin", [(CMB, Y2025)], reason="not_applicable")),
    FinCase("fin_maotai_undisclosed", "贵州茅台2026年年报的毛利率是多少",
            _expect("no_data", "gross_margin", [(MAOTAI, Y2026)], reason="not_disclosed"),
            valid_until=date(2026, 12, 31)),
    FinCase("fin_wly_q1_restated", "五粮液2025年一季报的营业收入是多少",
            _expect("value", "revenue", [(WULIANGYE, Q1_2025)]),
            known_issue="库内仍是更正前的 369.40 亿元, 公司 2026-04-30 已更正为 170.86 亿元"),
]
