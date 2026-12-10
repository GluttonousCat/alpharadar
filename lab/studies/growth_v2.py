"""Replay independent main-board and expanded-access v2.0 accounts, alongside the saved 721 rules."""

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
from lab.studies.support_release import audited_account
from lab.studies.v4_portfolio_audit import run as audit_cash
from skills.quant.growth import ACCESS, LIQUIDITY_YUAN, GrowthScreen, eligible
from skills.quant.service import meets_current_target
from tools.market.backtest_data import growth_disclosures, load_run, publish_suite
from workflows.quant.provenance import digest


CASES = {"721_half": ("base",), "main_original": ("base",), "main_no_defense": ("base",),
         "all_neutral": ("base",), "main_100m": ("base",), "all_100m": ("base",),
         "main": support_sizing.CASES, "all": support_sizing.CASES}
SIZING = dict(support_sizing.variants())["721_half"]


def select(stocks, screen, label):
    if label not in CASES:
        raise ValueError("Unknown growth comparison")
    if label == "721_half":
        return stocks
    access = label.split("_")[0]
    liquidity = 2 * LIQUIDITY_YUAN if label.endswith("_100m") else LIQUIDITY_YUAN
    daily = defaultdict(list)
    for stock in stocks:
        for signal in stock.signals:
            stamp = stock.times[signal["i"]]
            daily[stamp].append((stock.code, signal))
    selected = defaultdict(list)
    for stamp, proposals in daily.items():
        orders = screen.ranked(proposals, stamp, access, prefer_growth=label != "all_neutral",
                               liquidity=None if label == "main_original" else liquidity)
        for code, signal in orders:
            selected[code].append(signal)
    return [replace(s, signals=selected[s.code]) for s in stocks if s.code in selected]


def run_history(panel, reference, output, screen, prepared=None):
    stocks, ctx, membership, plan, rule, market, _ = support_sizing.history_inputs(panel, reference, prepared)
    ctx = replace(ctx, policies={day: SIZING(p) for day, p in ctx.policies.items()})
    paths = []
    for label, cases in CASES.items():
        source = select(stocks, screen, label)
        exit_rule = replace(rule, defend=label not in ("721_half", "main_original", "main_no_defense"))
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
    results, candidates = {}, {}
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
            if label in ACCESS and case == "base":
                for row in equity:
                    row["benchmarks"] = {"000300.SH": closes[row["date"]] / closes[summary["start"]]}
                for position in report["open_positions"]:
                    position["last_quote"] = data.ctx.clock[-1].isoformat()
                for trade in report["trades"] + report["open_positions"]:
                    proof = screen.evidence(trade["ts_code"], trade["signal_time"])
                    if (not eligible(trade["ts_code"], trade["entry_evidence"], label)
                            or proof != trade["entry_evidence"]["growth"]):
                        raise ValueError("Trade outside the mandate or inconsistent with signal-day financials")
                candidates[label] = dict(report, swing_exit=history["swing_exit"])
    write_json(output / "results.json", results)
    return candidates, results


def research_report(output, candidate, results, panel, access):
    key = access + "_base"
    base = results[key]
    mandate = ("沪深主板可参与，创业板和科创板不占资金或名额。" if access == "main" else
               "假设全期已开通双创。优先给创业板、科创板中营收增长且盈利的公司预留资金，其他股票仍可入选。")
    diagnostics = dict(
        group_label="主板可交易 · 研究" if access == "main" else "含双创 · 研究",
        access_mode=access, target_met=base["met"],
        input_source="2026 年样本内筛选。收益集中于二季度，区间已用于比较多种排序和退出方案。历史财报可能经修订，仍需独立样本验证。",
        strategy_notes=[
            mandate + "两档默认跳过银行，其他行业不设配额。",
            "成长标记依据为信号日之前披露的最新合并利润表，累计营业收入同比增长且归母净利润为正。报告期末距信号日最多 215 天。其他机会包括缺少可比财报的股票。",
            "同档优先考虑有前 20 日平均成交额记录且达到 5000 万元的信号，再沿用原支撑位排序。强势期按 70% / 20% / 10% 建仓，均衡期按 40% / 40% / 20% 建仓，风险系数为 0.35。",
            "保留 60F 双形态和 30F 量价复核。浮盈一度达到 5% 后若出现放量滞涨或小时破位，收盘后将保护线至少上移到此前峰值利润的一半，次日才可执行。",
            "单股计划上限为净值的 20%，计划风险上限为 0.35%。按 T+1、涨跌停、整手和费用约束撮合，单边滑点 0.05%。",
            f"若把成交额优先线提高到 1 亿元，同期净收益为 {results[access + '_100m_base']['net_pct']:.2f}%。",
        ],
        double_slippage_net_pct=results[access + "_stress"]["net_pct"],
        fresh_july_net_pct=results[access + "_july"]["net_pct"],
        **{k: base[k] for k in ("benchmark_pct", "excess_pp", "hourly_drawdown_pct", "quarterly_pct",
                                "style_exposure_pct", "board_exposure_pct", "elasticity")})
    sources = {"panel": digest(panel / "manifest.json"), "financials": digest(output / "financials.pkl"),
               "history": digest(output / f"{key}_full.json"), "forward": digest(output / f"forward/{key}.json"),
               "results": digest(output / "results.json")}
    return dict(candidate, strategy_id="dual_volume_elastic", strategy_version="v2.0",
                  execution_version="elastic-2-0", timeframe="60F", start=base["start"], end=base["end"],
                  universe_mode="combined", diagnostics=diagnostics, sources=sources)


def save_reports(output, candidates, results, panel):
    pair = {mode: research_report(output, candidates[mode], results, panel, mode) for mode in ACCESS}
    path = output / "reports.json"
    write_json(path, pair)
    suite = uuid5(NAMESPACE_URL, "alpharadar/elastic-2-0/" + digest(path))
    for mode, report in pair.items():
        report.update(suite_id=str(suite), run_id=str(uuid5(suite, mode)))
    write_json(path, pair)
    return read_json(path, strict=True)


def verify_account(report, access):
    metrics, details = report["metrics"], report["diagnostics"]
    met = meets_current_target(metrics["total_return_pct"], details["benchmark_pct"],
                               metrics["max_drawdown_pct"], details["hourly_drawdown_pct"])
    if (details["access_mode"] != access or details["target_met"] != met
            or not set(details["board_exposure_pct"]).issubset(ACCESS[access])
            or any(not eligible(p["ts_code"], p["entry_evidence"], access)
                   for p in report["trades"] + report["open_positions"])
            or not isclose(metrics["ending_equity"], report["config"]["base"]["initial_cash"]
                           + metrics["realized_pnl"] + sum(p["unrealized_pnl"] for p in report["open_positions"]),
                           rel_tol=0, abs_tol=.01)):
        raise ValueError("Research account failed target, access or cash verification")


def publish_verified(pair):
    for mode in ACCESS:
        verify_account(pair[mode], mode)
    publish_suite([pair[mode] for mode in ACCESS])
    for report in pair.values():
        saved = load_run(report["run_id"], 0, len(report["trades"]) + 1)
        if not saved or any(saved[key] != value for key, value in report.items()):
            raise ValueError("Published research account differs from verified account")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("panel", "reference", "output", "forward"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--prepared", type=Path, help="Trusted local entry_budget_study cache")
    parser.add_argument("--through", default="2026-12-09")
    parser.add_argument("--publish", action="store_true", help="Append both verified v2.0 research accounts")
    args = parser.parse_args()
    get_config()
    args.output.mkdir(parents=True, exist_ok=False)
    disclosures = growth_disclosures("2026-01-05", args.through)
    disclosures.to_pickle(args.output / "financials.pkl")
    screen = GrowthScreen(disclosures)
    run_history(args.panel, args.reference, args.output, screen, args.prepared)
    data = support_forward.prepare(args.forward, end=args.through)
    candidates, results = extend(args.panel, args.reference, args.output, data, screen)
    pair = save_reports(args.output, candidates, results, args.panel)
    if args.publish:
        publish_verified(pair)
    for mode in ACCESS:
        print(pair[mode]["run_id"], results[mode + "_base"])
