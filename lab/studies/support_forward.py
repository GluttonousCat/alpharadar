"""Replay a flat account from published v1.6 closes, without publishing to the warehouse."""

from collections import defaultdict
from dataclasses import dataclass, replace
from math import isclose, isfinite
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from core.config import get_config
from lab.backtests.mtf import window_series
from lab.inputs.swing_bars import blocks
from lab.quant.progressive_exit import ProgressiveExit
from lab.quant.swing_exit import BAR_END_MINUTES
from lab.studies.hourly_drawdown import mark_account
from lab.studies.resonance_swing_exit import check_buys, evaluate
from lab.studies.support_release import EXECUTION, VERSION
from lab.studies.v4_portfolio_audit import audit_ledger
from skills.quant.adaptive_policy import SessionPolicy
from skills.quant.resonance_allocation import CAMPAIGN_WEIGHT_LIMIT
from skills.quant.tranches import PLAN_532
from skills.quant.v4_bid_curve import bid_curve, declare_limits
from tools.market.backtest_data import benchmarks, quotes
from tools.market.trend_data import load_dashboard, tracking_calendar, visible_close_snapshot
from workflows.quant.features.v4_context import V4Context, stock_limits
from workflows.quant.features.v4_features import prepare_stock
from workflows.quant.features.v4_limits import load_limits
from workflows.quant.features.v4_universe import START


@dataclass
class ForwardData:
    stocks: list
    ctx: V4Context
    csi300_closes: dict
    source_sessions: dict
    universe: dict
    boards: dict
    daily: dict
    marks: dict
    scales: dict
    halves: dict


def _published(day, next_session):
    deadline = pd.Timestamp(next_session, tz=ZoneInfo("Asia/Shanghai")) + pd.Timedelta(hours=9, minutes=15)
    run = visible_close_snapshot(next_session, deadline.to_pydatetime())
    cutoff = day + " 15:00:00"
    version = "60f-resonance-" + VERSION
    if (not run or run["as_of"] != cutoff or run["version"] != version
            or not pd.Timestamp(cutoff, tz=deadline.tz) <= pd.Timestamp(run["created_at"]) <= deadline):
        raise ValueError(f"Missing timely {version} close for {day}")
    meta = run["metadata"]
    if (meta.get("reconstructed") or meta["strategy_version"] != version
            or meta["config"]["allocation_revision"] != EXECUTION
            or meta["market_policy"]["observed_date"] != day or meta["market_breadth"]["cutoff"] != cutoff):
        raise ValueError(f"Invalid close policy on {day}")
    rows = load_dashboard(run["run_id"])["data"]
    universe = {row["ts_code"] for row in rows}
    orders = [row for row in rows if row.get("eligible")]
    if (len(rows) != len(universe) or len(rows) != meta["universe"] or len(orders) != meta["eligible"]
            or sum(bool(r.get("setup_watch")) for r in rows) != meta["opportunity_watch"]
            or len({r["opportunity_rank"] for r in orders}) != len(orders)
            or any(r["bar_end"] != cutoff or not r["setup_watch"] or not r["evidence"].get("opportunity_lane")
                   or pd.Timestamp(r["trend60"]["origin"]) > pd.Timestamp(cutoff) for r in orders)):
        raise ValueError(f"Inconsistent published reservations on {day}")
    receipt = dict(run_id=run["run_id"], created_at=run["created_at"], eligible=len(orders))
    return SessionPolicy(**meta["market_policy"]), orders, universe, receipt


def _stock(member, raw, calendar, market, dates, orders, limits):
    code = member["ts_code"]
    stock, issue = prepare_stock(member, raw, market, calendar, max_entry_risk_pct=8.)
    if issue:
        raise ValueError(f"Missing source bars for {code}: {issue}")
    stock.data.update(blocks(stock, raw["30F"], raw["60F"]))
    stock = window_series([stock], dates[0], dates[-1])[0]
    stock, coverage = stock_limits(stock, limits.loc[code])
    days = pd.DatetimeIndex(dates)
    if (coverage["missing"] or not stock.times.normalize().equals(days)
            or not all(np.isfinite(stock.data[k]).all() for k in ("atr", "trail_a"))):
        raise ValueError(f"Missing daily quotes, limits or indicators for {code}")
    for period, minutes in (("30F", BAR_END_MINUTES), ("60F", BAR_END_MINUTES[1::2])):
        bars = raw[period]
        actual = pd.DatetimeIndex(bars.bar_end[bars.bar_end >= days[0]])
        expected = pd.DatetimeIndex([d + pd.Timedelta(minutes=m) for d in days for m in minutes])
        if not actual.equals(expected):
            raise ValueError(f"Missing or shifted {period} bars for {code}")
    signals = []
    for day, row in orders:
        i = days.get_loc(pd.Timestamp(day))
        proof = row["evidence"]
        if (not isclose(stock.data["close"][i], row["metrics"]["close"], abs_tol=1e-8)
                or not 0 < row["stop_price"] < row["metrics"]["close"]
                or proof.get("declared_auction_limit") != row["auction_limit"]):
            raise ValueError(f"Screen and execution prices disagree on {day} for {code}")
        signals.append(dict(i=i, family=row["pattern"], leg=row["trend60"]["origin"], preferred=True,
                            score=-row["opportunity_rank"], stop=row["stop_price"] * stock.data["scale"][i],
                            evidence=proof))
    return replace(stock, signals=signals)


def prepare(folder, start="2026-11-27", end="2026-12-09"):
    """Read only. The first close anchors NAV and can generate orders for the next session."""
    get_config()
    calendar = tracking_calendar(START, end)
    dates = [d for d in calendar if d >= start]
    if len(dates) < 2 or dates[0] != start or dates[-1] != end:
        raise ValueError("Incomplete forward calendar")
    market = pd.DataFrame(benchmarks(START, end))
    market = market.loc[market.ts_code.eq("000300.SH")].sort_values("trade_date")
    closes = market.set_index(market.trade_date.astype(str), verify_integrity=True).close.astype(float)
    if list(closes.index) != calendar or not (np.isfinite(closes) & closes.gt(0)).all():
        raise ValueError("Missing CSI 300 session")
    policies, receipts, universe, boards = {}, {}, {}, {}
    proposals = defaultdict(list)
    for i, day in enumerate(dates):
        # The final snapshot cannot generate any executions in this interval.
        following = dates[i + 1] if i + 1 < len(dates) else str((pd.Timestamp(day) + pd.Timedelta(days=1)).date())
        policy, orders, universe[pd.Timestamp(day)], receipts[day] = _published(day, following)
        policies[pd.Timestamp(day)] = policy
        for row in orders:
            code = row["ts_code"]
            proposals[code].append((day, row))
            boards[code] = row["board"]
    codes = sorted(proposals)
    ctx = V4Context(pd.DatetimeIndex(dates) + pd.Timedelta(hours=15), policies, frozenset())
    limits = load_limits(folder)
    groups = {p: dict(tuple(quotes(codes, START, end, p).groupby("ts_code")))
              for p in ("1D", "60F", "30F")} if codes else {}
    data = ForwardData([], ctx, closes.loc[dates].to_dict(), receipts, universe, boards, {}, {}, {}, {})
    for code in codes:
        raw = {p: group[code] for p, group in groups.items()}
        stock = _stock(proposals[code][0][1], raw, calendar, market, dates, proposals[code], limits)
        data.stocks.append(stock)
        days = stock.times.normalize()
        d = stock.data
        data.daily[code] = pd.DataFrame({k: d[k] for k in ("open", "close", "scale", "up_limit", "down_limit")},
                                        index=days)
        for i, day in enumerate(days):
            data.scales[code, day] = d["scale"][i]
            data.marks[code, stock.times[i]] = d["adjusted_close"][i]
        for r in raw["60F"].loc[lambda f: f.bar_end.ge(days[0]) & f.bar_end.dt.hour.ne(15)].itertuples():
            if r.volume > 0 and isfinite(r.close) and r.close > 0:
                data.marks[code, r.bar_end] = float(r.close) * data.scales[code, r.bar_end.normalize()]
        for r in raw["30F"].loc[lambda f: f.bar_end.ge(days[0])].itertuples():
            data.halves[code, r.bar_end] = (float(r.high), float(r.volume), float(r.open))
    for stock in declare_limits(data.stocks, policies, bid_curve("original")):
        for sig in stock.signals:
            day = str(stock.times[sig["i"]].date())
            row = dict(proposals[stock.code])[day]
            if sig["evidence"].get("declared_auction_limit") != row["auction_limit"]:
                raise ValueError(f"Declared bid changed for {stock.code} on {day}")
    return data


def replay(data, *, initial_cash, consumed=(), slippage=.0005, policy_transform=None, rule=None, initial_peak=None):
    """Use the original ranked orders. Only previously unconsumed signal identities can enter."""
    consumed = set(consumed)
    series = [replace(s, signals=[v for v in s.signals if (s.code, v["family"], v["leg"]) not in consumed])
              for s in data.stocks]
    ctx = data.ctx
    if policy_transform:
        policies = {}
        for day, original in ctx.policies.items():
            policy = policy_transform(original)
            if policy.observed_date != original.observed_date or policy.regime != original.regime:
                raise ValueError("A policy transform cannot redate or reprice a published order")
            policies[day] = policy
        ctx = replace(ctx, policies=policies)
    rule = rule or ProgressiveExit("smaller_trims", support=True, name_cap=CAMPAIGN_WEIGHT_LIMIT)
    base = replace(PLAN_532.base, initial_cash=initial_cash, slippage=slippage, max_entry_risk_pct=8.,
                   min_trend_holding_bars=4)
    report = evaluate(series, ctx, replace(PLAN_532, base=base), rule, share_budget=True)
    check_buys(report, data.universe)
    report["ledger"] = audit_ledger(report, data.daily, data.boards, data.halves)
    report["hourly"] = mark_account(report, data.marks, data.scales, initial_peak=initial_peak)
    if report["hourly"]["stale_position_marks"]:
        raise ValueError("Missing hourly position marks")
    report.update(csi300_closes=data.csi300_closes, source_sessions=data.source_sessions)
    return report
