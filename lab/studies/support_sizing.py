"""Replay the v1.6 reservations with alternate entry weights, without publishing runs."""

import argparse
from dataclasses import replace
from functools import partial
from math import isclose
from pathlib import Path

import pandas as pd

from core.local_state import read_json, write_json
from lab.backtests.mtf import window_series
from lab.quant.progressive_exit import ProgressiveExit
from lab.studies import support_forward
from lab.studies.entry_budget_study import prepare, quarterly
from lab.studies.hourly_drawdown import run as audit_hourly
from lab.studies.hourly_participation import account
from lab.studies.resonance_swing_exit import guarded_context
from lab.studies.support_priority import rank_orders
from lab.studies.support_release import NAME, audited_account
from lab.studies.v4_benchmark_chart import comparison
from lab.studies.v4_portfolio_audit import run as audit_cash
from skills.quant.exit_windows import exit_terms
from skills.quant.metrics import summarize
from skills.quant.service import meets_current_target
from skills.quant.tranches import PLAN_532
from tools.market.universe import strategy_member
from workflows.quant.provenance import digest


CASES = ("base", "stress", "july")


def size_entries(policy, *, weights, balanced_scale):
    """Keep existing pauses, exposure caps, exit rules and the per-name risk ceiling."""
    if policy.state == "full":
        return replace(policy, entry_weights=weights)
    if policy.state == "balanced":
        return replace(policy, risk_multiplier=policy.risk_multiplier * balanced_scale)
    return policy


def variants():
    for split in ("532", "622", "721"):
        for scale in (1., .5):
            name = split + ("_half" if scale < 1 else "")
            yield name, partial(size_entries, weights=tuple(int(w) / 10 for w in split), balanced_scale=scale)


def history_inputs(panel, reference, prepared=None, *, member_filter=strategy_member):
    control, _, _ = audited_account(reference / "support_priority" / NAME)
    receipt = read_json(reference / "entry_distance_v1_5/results.json", strict=True)
    if (digest(panel / "manifest.json") != receipt["inputs"]["panel"]
            or digest(panel / "context.pkl") != read_json(panel / "manifest.json", strict=True)["context"]["sha256"]):
        raise ValueError("Frozen panel or benchmark changed")
    stocks, ctx, eligible = (prepare(panel, reference, receipt, member_filter=member_filter) if prepared is None
                             else pd.read_pickle(prepared))
    stocks = rank_orders(stocks)
    ctx, plan = exit_terms(ctx, "keep_tail", PLAN_532, max_entry_risk_pct=8.)
    ctx, _ = guarded_context(reference, reference / "sector_gap", ctx)
    rule = ProgressiveExit(**control["swing_exit"])
    market = pd.read_pickle(panel / "context.pkl")["market"]
    return stocks, ctx, eligible, plan, rule, market, control


def replay_case(stocks, ctx, eligible, plan, rule, market, case):
    if case not in CASES:
        raise ValueError(f"Unknown sizing case: {case}")
    if case == "july":
        ctx = replace(ctx, clock=ctx.clock[ctx.clock >= "2026-07-01"])
        stocks = window_series(stocks, "2026-07-01", str(ctx.clock[-1].date()))
    elif case == "stress":
        plan = replace(plan, base=replace(plan.base, slippage=2 * plan.base.slippage))
    report, _ = account(stocks, ctx, eligible, plan, rule, market, share_budget=True)
    return report


def run_history(panel, reference, output, *, prepared=None):
    stocks, ctx, eligible, plan, rule, market, control = history_inputs(panel, reference, prepared)
    paths = []
    for label, transform in variants():
        policies = {day: transform(p) for day, p in ctx.policies.items()}
        for case in CASES:
            report = replay_case(stocks, replace(ctx, policies=policies), eligible, plan, rule, market, case)
            path = output / f"{label}_{case}_full.json"
            write_json(path, report)
            paths.append(path)
            if label == "532":
                expected = control
                if case != "base":
                    name = "double_slippage" if case == "stress" else "fresh_july"
                    expected, _, _ = audited_account(reference / "entry_cost_stress" / f"{name}_full.json")
                saved = read_json(path, strict=True)
                if any(saved[k] != expected[k] for k in ("equity", "reservations", "trades", "open_positions")):
                    raise ValueError(f"v1.6 {case} did not reproduce")
    audit_cash(panel, paths)
    audit_hourly(panel, output)


def cash_bridge(reference):
    """The four archived sessions have no executable reservations under any reduced budget."""
    root = reference / "support_priority"
    folder = root / "tail_to_2026-11-27"
    archived, ledger, _ = audited_account(folder / NAME)
    receipt = read_json(folder / "results.json", strict=True)
    closes = dict(sorted(receipt["csi300_closes"].items()))
    dates = list(closes)
    if (receipt["base_report_sha256"] != digest(root / NAME)
            or receipt["report_sha256"] != ledger["report_sha256"]
            or dates != [r["date"] for r in archived["equity"][-5:]]
            or any(receipt["source_sessions"][d]["eligible"] for d in dates[:-1])
            or any(r["orders"] for r in archived["reservations"][-4:])
            or any(r["positions"] for r in archived["equity"][-5:])):
        raise ValueError("Cannot assume a cash-only bridge")
    return closes


def joined_account(history, hourly, bridge, tail, market):
    """Join at flat closing balances. Include each date once and carry the original high-water mark."""
    last = history["equity"][-1]
    cash = last["cash"]
    dates = sorted(bridge)
    start, end = dates[0], dates[-1]
    if (history["open_positions"] or last["positions"] or last["equity"] != cash or last["date"] != start
            or tail["equity"][0]["date"] != end or tail["config"]["base"]["initial_cash"] != cash
            or tail["equity"][0]["equity"] != cash or tail["equity"][0]["positions"]
            or tail["csi300_closes"][end] != bridge[end]
            or tail["hourly"]["stale_position_marks"] or hourly["stale_position_marks"]):
        raise ValueError("Invalid forward balance, price or session boundary")
    equity = (history["equity"] + [dict(date=d, equity=cash, cash=cash, positions=0, exposure=0.) for d in dates[1:-1]]
              + tail["equity"])
    closes = {**bridge, **tail["csi300_closes"]}
    if [r["date"] for r in equity[len(history["equity"]) - 1:]] != sorted(closes):
        raise ValueError("Forward dates differ from the index calendar")
    current = market.loc[market.ts_code.eq("000300.SH"), ["trade_date", "close"]]
    prices = current.set_index(current.trade_date.astype(str), verify_integrity=True).close.astype(float)
    if not isclose(prices.at[start], bridge[start], abs_tol=1e-8):
        raise ValueError("Frozen and forward benchmarks disagree")
    extension = pd.DataFrame([dict(ts_code="000300.SH", trade_date=d, close=c)
                              for d, c in closes.items() if d != start])
    combined = dict(equity=equity, config=history["config"], trades=history["trades"] + tail["trades"],
                    open_positions=tail["open_positions"])
    curve = comparison(combined, pd.concat([market, extension]))
    cfg = history["config"]["base"]
    metrics = summarize(equity, combined["trades"], cfg["initial_cash"], len(tail["open_positions"]))
    metrics["realized_pnl"] += sum(p.get("partial_realized_pnl", 0) for p in tail["open_positions"])
    for key in ("buy_fills", "sell_fills", "total_fees"):
        if key in history["metrics"] and key in tail["metrics"]:
            metrics[key] = history["metrics"][key] + tail["metrics"][key]
    combined["metrics"] = metrics
    net = metrics["total_return_pct"]
    benchmark = curve.hs300.iloc[-1]
    dd = max(hourly["drawdown_pct"], tail["hourly"]["drawdown_pct"])
    unrealized = sum(p["unrealized_pnl"] for p in tail["open_positions"])
    summary = dict(start=equity[0]["date"], end=equity[-1]["date"], sessions=len(equity), net_pct=net,
                benchmark_pct=benchmark, excess_pp=net - benchmark, daily_drawdown_pct=metrics["max_drawdown_pct"],
                hourly_drawdown_pct=dd, met=meets_current_target(net, benchmark, metrics["max_drawdown_pct"], dd),
                closed=metrics["closed_trades"], open=metrics["open_positions"], ending_nav=metrics["ending_equity"],
                fees=metrics["total_fees"],
                unrealized_pnl=unrealized, realized_pct=net - 100 * unrealized / cfg["initial_cash"],
                slippage=cfg["slippage"], quarterly_pct=quarterly(combined),
                through_nov23_pct=history["metrics"]["total_return_pct"],
                forward_pct=tail["metrics"]["total_return_pct"])
    return combined, summary, {**prices.to_dict(), **closes}


def continuous(history, hourly, bridge, tail, market):
    return joined_account(history, hourly, bridge, tail, market)[1]


def extend(panel, reference, output, forward, *, through):
    bridge = cash_bridge(reference)
    market = pd.read_pickle(panel / "context.pkl")["market"]
    data = support_forward.prepare(forward, start=max(bridge), end=through)
    hours = read_json(output / "hourly_drawdown.json", strict=True)
    results = {}
    for label, transform in variants():
        for case in CASES:
            key = f"{label}_{case}"
            path = output / (key + "_full.json")
            history, _, _ = audited_account(path)
            cfg = history["config"]["base"]
            hourly = hours[path.name]
            tail = support_forward.replay(
                data, initial_cash=history["metrics"]["ending_equity"], initial_peak=hourly["peak_nav"],
                consumed={(p["ts_code"], p["family"], p["leg"]) for p in history["trades"]},
                slippage=cfg["slippage"], policy_transform=transform, rule=ProgressiveExit(**history["swing_exit"]))
            results[key] = continuous(history, hourly, bridge, tail, market)
            write_json(output / "forward" / (key + ".json"), tail)
    write_json(output / "results.json", results)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("panel", "reference", "output", "forward"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--prepared", type=Path, help="Trusted local entry_budget_study cache")
    parser.add_argument("--through", default="2026-12-09", help="Last completed session with a published screen")
    args = parser.parse_args()
    run_history(args.panel, args.reference, args.output, prepared=args.prepared)
    print(extend(args.panel, args.reference, args.output, args.forward, through=args.through))
