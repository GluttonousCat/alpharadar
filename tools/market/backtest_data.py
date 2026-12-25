"""Local-only quant data and results boundary."""

import numpy as np
import pandas as pd

from storage.repositories.market_breadth import market_breadth_inputs
from storage.repositories.backtest import (
    income_disclosures,
    publish as publish_run,
    publish_suite,
    quotes,
    benchmarks,
    list_runs,
    load_run,
    release_fills,
    observed_dates,
    mark_suite_superseded,
    input_dates,
    workspace_availability as _workspace_source_dates,
)

__all__ = [
    "growth_disclosures",
    "market_breadth_inputs",
    "publish_run",
    "publish_suite",
    "quotes",
    "benchmarks",
    "list_runs",
    "load_run",
    "release_fills",
    "observed_dates",
    "mark_suite_superseded",
    "input_dates",
    "workspace_availability",
]


def workspace_availability():
    """Summarize the same local inputs used by the workspace backtest."""
    sources = _workspace_source_dates()
    coverage = [
        {"kind": kind, "available_end": sources.get(kind), "note": note}
        for kind, note in (
            ("minute", "本地未复权 60 分钟线，用于盘后条件计算。"),
            ("daily", "日 K 用于日线条件、执行价格与流动性。"),
            ("factors", "按交易日关联个股复权因子。"),
            ("price_limits", "用真实涨跌停价约束模拟成交。"),
        )
    ]
    dates = [item["available_end"] for item in coverage]
    return {"sources": sources, "available_end": min(dates) if all(dates) else None, "coverage": coverage}


def growth_disclosures(start, end):
    """Consolidated YTD growth, including a one-year warm-up of reporting periods.

    Use the latest end_date with ann_date strictly before the decision day.
    Dates are conservative disclosure dates, amounts are yuan and YoY is in
    percent. The warehouse retains one version per period and report type.
    A later restatement cannot be used as an earlier comparison base.
    """
    first, last = pd.Timestamp(start), pd.Timestamp(end)
    if pd.isna(first) or pd.isna(last) or first > last:
        raise ValueError("Invalid growth disclosure window")
    fields = ["ts_code", "end_date", "ann_date", "revenue", "net_profit"]
    rows = income_disclosures(first.date(), last.date()).copy()
    for key in ("end_date", "ann_date", "f_ann_date"):
        rows[key] = pd.to_datetime(rows[key])
    rows["ann_date"] = rows[["ann_date", "f_ann_date"]].max(axis=1, skipna=False)
    rows = rows.loc[rows.end_date.le(rows.ann_date) & rows.ann_date.le(last)].copy()
    for key in ("revenue", "net_profit"):
        values = pd.to_numeric(rows[key])
        rows[key] = values.where(np.isfinite(values))

    prior = rows[fields].copy()
    prior["end_date"] += pd.DateOffset(years=1)
    paired = rows.merge(prior, on=["ts_code", "end_date"], how="left",
                        suffixes=("", "_prior"), validate="one_to_one")
    available = paired.ann_date_prior.le(paired.ann_date)
    for key, growth in (("revenue", "revenue_yoy_pct"), ("net_profit", "profit_yoy_pct")):
        base = paired[key + "_prior"]
        paired[growth] = (paired[key] / base.where(available & base.gt(0)) - 1) * 100
    columns = [*fields, "revenue_yoy_pct", "profit_yoy_pct"]
    return (paired.loc[paired.end_date.ge(first - pd.DateOffset(years=1)), columns]
            .sort_values(["ts_code", "ann_date", "end_date"], ignore_index=True))
