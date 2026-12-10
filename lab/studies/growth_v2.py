"""Replay one non-ST account and its cost, start-date and ranking sensitivities."""

import argparse
from collections import Counter, defaultdict
from dataclasses import replace
from math import isclose
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import pandas as pd

from core.config import get_config
from core.local_state import read_json, write_json
from lab.quant.progressive_exit import ProgressiveExit
from lab.studies import support_forward, support_sizing
from lab.studies.elastic_metrics import elasticity
from lab.studies.hourly_drawdown import run as audit_hourly
from lab.studies.resonance_replay import dated
from lab.studies.support_release import audited_account
from lab.studies.v4_portfolio_audit import run as audit_cash
from skills.quant.growth import (
    ACCESS, LIQUIDITY_YUAN, PEAK_PROTECTION_TRIGGER, GrowthScreen, eligible, pool_member, pool_sizing,
)
from skills.quant.service import meets_current_target
from tools.market.backtest_data import growth_disclosures, load_run, publish_run
from tools.market.universe import risk_name
from workflows.quant.provenance import digest


CASES = {"pool": support_sizing.CASES, "pool_100m": ("base",), "pool_neutral": ("base",)}
SIZING = pool_sizing


def select(stocks, screen, label):
    if label == "721_half":
        return stocks
    if label not in CASES and label not in ACCESS:
        raise ValueError("Unknown growth comparison")
    access = label.split("_")[0]
    liquidity = 2 * LIQUIDITY_YUAN if label.endswith("_100m") else LIQUIDITY_YUAN
    daily = defaultdict(list)
    for stock in stocks:
        for signal in stock.signals:
            stamp = stock.times[signal["i"]]
            daily[stamp].append((stock.code, signal))
    selected = defaultdict(list)
    for stamp, proposals in daily.items():
        orders = screen.ranked(proposals, stamp, access, prefer_growth=label != "pool_neutral",
                               liquidity=liquidity)
        for code, signal in orders:
            selected[code].append(signal)
    return [replace(s, signals=selected[s.code]) for s in stocks if s.code in selected]


def verify_membership(members, names, membership, clock):
    """Reject cached signals built from a narrower pool, even on days with no fills."""
    universe = {row["ts_code"] for row in members if pool_member(row)}
    names = names.assign(risk=names.name.map(risk_name))
    for day in clock.normalize().unique():
        active = dated(names, "start_date", "end_date", day.strftime("%Y%m%d"))
        allowed = set(active.ts_code) - set(active.loc[active.risk, "ts_code"])
        if membership.get(day) != allowed.intersection(universe):
            raise ValueError(f"Pool membership changed on {day.date()}, rebuild without --prepared")


def run_history(panel, reference, output, screen, prepared=None):
    stocks, ctx, membership, plan, rule, market, _ = support_sizing.history_inputs(
        panel, reference, prepared, member_filter=pool_member)
    if prepared is not None:
        verify_membership(read_json(panel / "manifest.json", strict=True)["members"],
                          pd.read_csv(reference / "names.csv.gz", dtype=str), membership, ctx.clock)
    ctx = replace(ctx, policies={day: SIZING(p) for day, p in ctx.policies.items()})
    paths = []
    for label, cases in CASES.items():
        source = select(stocks, screen, label)
        exit_rule = replace(rule, defend=True, targets=(PEAK_PROTECTION_TRIGGER, rule.targets[1]))
        for case in cases:
            report = support_sizing.replay_case(source, ctx, membership, plan, exit_rule, market, case)
            path = output / f"{label}_{case}_full.json"
            write_json(path, report)
            paths.append(path)
    audit_cash(panel, paths)
    audit_hourly(panel, output)


def exposure(equity, *ledgers):
    """Weight by daily closing market value, excluding cash, across both account segments."""
    values = Counter()
    styles = Counter()
    for ledger in ledgers:
        styles.update(ledger["style_values"])
        for board, record in ledger["boards"].items():
            values[board] += record["closing_value_sum"]
    total = sum(values.values())
    if (not isclose(total, sum(r["equity"] - r["cash"] for r in equity), rel_tol=0, abs_tol=.01)
            or not isclose(total, sum(styles.values()), rel_tol=0, abs_tol=.01)):
        raise ValueError("Board or style values disagree with portfolio holdings")

    def weights(groups):
        return {k: 100 * v / total for k, v in sorted(groups.items())} if total else {}
    return weights(values), weights(styles)


def extend(panel, reference, output, data, screen):
    bridge = support_sizing.cash_bridge(reference)
    market = pd.read_pickle(panel / "context.pkl")["market"]
    hours = read_json(output / "hourly_drawdown.json", strict=True)
    results = {}
    for label, cases in CASES.items():
        selected = replace(data, stocks=select(data.stocks, screen, label))
        for case in cases:
            key = f"{label}_{case}"
            path = output / (key + "_full.json")
            history, ledger, _ = audited_account(path)
            hourly = hours[path.name]
            tail = support_forward.replay(
                selected, initial_cash=history["metrics"]["ending_equity"], initial_peak=hourly["peak_nav"],
                consumed={(p["ts_code"], p["family"], p["leg"]) for p in history["trades"]},
                slippage=history["config"]["base"]["slippage"], policy_transform=SIZING,
                rule=ProgressiveExit(**history["swing_exit"]))
            write_json(output / "forward" / (key + ".json"), tail)
            report, summary, closes = support_sizing.joined_account(history, hourly, bridge, tail, market)
            equity = report["equity"]
            boards, styles = exposure(equity, ledger, tail["ledger"])
            summary.update(board_exposure_pct=boards, style_exposure_pct=styles, elasticity=elasticity(equity, closes))
            results[key] = summary
            if key == "pool_base":
                for row in equity:
                    row["benchmarks"] = {"000300.SH": closes[row["date"]] / closes[summary["start"]]}
                for position in report["open_positions"]:
                    position["last_quote"] = data.ctx.clock[-1].isoformat()
                for trade in report["trades"] + report["open_positions"]:
                    proof = screen.evidence(trade["ts_code"], trade["signal_time"])
                    if (not eligible(trade["ts_code"], trade["entry_evidence"], label)
                            or proof != trade["entry_evidence"]["growth"]):
                        raise ValueError("Trade outside the mandate or inconsistent with signal-day financials")
                candidate = dict(report, swing_exit=history["swing_exit"])
    write_json(output / "results.json", results)
    return candidate, results


def research_report(output, candidate, results, panel):
    key = "pool_base"
    base = results[key]
    diagnostics = dict(
        group_label="非 ST 全池 · 研究", access_mode="pool", target_met=base["met"],
        input_source="沪深非 ST 股票共用一个账户，银行参与。北交所缺少完整历史覆盖。2026 年区间已用于选参，财报可能经修订，存在名单存续偏差。",
        strategy_notes=[
            "主板、创业板、科创板统一预留资金，不按行业或账户权限分组。双创中营收增长且盈利的股票优先，其他股票仍可入选。",
            "成长标记依据为信号日之前披露的最新合并利润表，累计营业收入同比增长且归母净利润为正。报告期末距信号日最多 215 天。其他机会包括缺少可比财报的股票。",
            "同档优先考虑有前 20 日平均成交额记录且达到 5000 万元的信号，再沿用原支撑位排序。强势期按 70% / 20% / 10% 建仓，均衡期按 40% / 40% / 20% 建仓，风险系数为 0.35。",
            "保留 60F 双形态和 30F 量价复核。浮盈一度达到 5% 后若出现放量滞涨或小时破位，收盘后将保护线至少上移到此前峰值利润的一半，次日才可执行。",
            "单股计划上限为净值的 20%，计划风险上限为 0.35%。按 T+1、涨跌停、整手和费用约束撮合，单边滑点 0.05%。",
            "次日按开盘价核量并按同一开盘价加减滑点撮合。全日成交量用于判断有无交易。除权按复权份额近似，部分卖出股数带小数。",
            f"若把成交额优先线提高到 1 亿元，同期净收益为 {results['pool_100m_base']['net_pct']:.2f}%。取消成长优先后为 {results['pool_neutral_base']['net_pct']:.2f}%。",
        ],
        double_slippage_net_pct=results["pool_stress"]["net_pct"],
        fresh_july_net_pct=results["pool_july"]["net_pct"],
        **{k: base[k] for k in ("benchmark_pct", "excess_pp", "hourly_drawdown_pct", "quarterly_pct",
                                "style_exposure_pct", "board_exposure_pct", "elasticity")})
    sources = {"panel": digest(panel / "manifest.json"), "financials": digest(output / "financials.pkl"),
               "history": digest(output / f"{key}_full.json"), "forward": digest(output / f"forward/{key}.json"),
               "results": digest(output / "results.json")}
    return dict(candidate, strategy_id="dual_volume_elastic", strategy_version="v2.0",
                  execution_version="elastic-2-0-pool", timeframe="60F", start=base["start"], end=base["end"],
                  universe_mode="combined", diagnostics=diagnostics, sources=sources)


def save_report(output, candidate, results, panel):
    report = research_report(output, candidate, results, panel)
    verify_account(report, "pool")
    path = output / "report.json"
    write_json(path, report)
    suite = uuid5(NAMESPACE_URL, "alpharadar/elastic-2-0-pool/" + digest(path))
    report.update(suite_id=str(suite), run_id=str(uuid5(suite, "pool")))
    write_json(path, report)
    return read_json(path, strict=True)


def verify_account(report, access):
    metrics, details = report["metrics"], report["diagnostics"]
    met = meets_current_target(metrics["total_return_pct"], details["benchmark_pct"],
                               metrics["max_drawdown_pct"], details["hourly_drawdown_pct"])
    if (details["access_mode"] != access or details["target_met"] != met
            or not set(details["board_exposure_pct"]).issubset(ACCESS[access])
            or (access == "pool" and any(risk_name(p["name"]) for p in report["trades"] + report["open_positions"]))
            or any(not eligible(p["ts_code"], p["entry_evidence"], access)
                   for p in report["trades"] + report["open_positions"])
            or not isclose(metrics["ending_equity"], report["config"]["base"]["initial_cash"]
                           + metrics["realized_pnl"] + sum(p["unrealized_pnl"] for p in report["open_positions"]),
                           rel_tol=0, abs_tol=.01)):
        raise ValueError("Research account failed target, access or cash verification")


def publish_verified(report):
    verify_account(report, "pool")
    count = len(report["trades"]) + 1
    saved = load_run(report["run_id"], 0, count)
    if not saved:
        publish_run(report)
        saved = load_run(report["run_id"], 0, count)
    if not saved or any(saved[key] != value for key, value in report.items()):
        raise ValueError("Published research account differs from verified account")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("panel", "reference", "output", "forward"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--prepared", type=Path, help="Trusted local entry_budget_study cache")
    parser.add_argument("--through", default="2026-12-09")
    parser.add_argument("--publish", action="store_true", help="Append the audited non-ST research account")
    args = parser.parse_args()
    get_config()
    args.output.mkdir(parents=True, exist_ok=False)
    disclosures = growth_disclosures("2026-01-05", args.through)
    disclosures.to_pickle(args.output / "financials.pkl")
    screen = GrowthScreen(disclosures)
    run_history(args.panel, args.reference, args.output, screen, args.prepared)
    data = support_forward.prepare(args.forward, end=args.through)
    candidate, results = extend(args.panel, args.reference, args.output, data, screen)
    report = save_report(args.output, candidate, results, args.panel)
    if args.publish:
        publish_verified(report)
    print(report["run_id"], results["pool_base"])
