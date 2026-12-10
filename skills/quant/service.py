"""Read-only quant application service; simulations stay in offline jobs."""

from decimal import Decimal
from math import isfinite

from tools.market.backtest_data import list_runs, load_run
from skills.quant.resonance_allocation import CAMPAIGN_WEIGHT_LIMIT, SUPPORT_PRIORITY_PCT
from skills.trend import family_risk_limit
from skills.trend.resonance import EXECUTION, MAX_ENTRY_RISK_PCT, RELEASE


RETURN_TARGET = {"minimum_net_pct": 8, "minimum_excess_pp": 5}
RUNNER_TARGET = {"minimum_net_pct": 12, "minimum_excess_pp": 5, "maximum_drawdown_pct": 3.5}
RISK8_TARGET = {**RUNNER_TARGET, "minimum_net_pct": 10}
CURRENT_TARGET = {**RISK8_TARGET, "minimum_excess_pp": 15, "excess_strict": True}
REPORT_STRATEGIES = ("dual_volume_release", "dual_volume_elastic")


def meets_current_target(net_pct, benchmark_pct, daily_drawdown_pct, hourly_drawdown_pct):
    """Compare unrounded period returns in percentage points for v1.6 and v2.0."""
    values = net_pct, benchmark_pct, daily_drawdown_pct, hourly_drawdown_pct
    if not all(value is not None and isfinite(value) for value in values):
        return False
    # Avoid crossing the strict threshold on a binary subtraction such as 16.1 - 1.1.
    excess = Decimal(str(net_pct)) - Decimal(str(benchmark_pct))
    return bool(net_pct >= CURRENT_TARGET["minimum_net_pct"]
                and excess > CURRENT_TARGET["minimum_excess_pp"]
                and 0 <= daily_drawdown_pct <= CURRENT_TARGET["maximum_drawdown_pct"]
                and 0 <= hourly_drawdown_pct <= CURRENT_TARGET["maximum_drawdown_pct"])


def return_target(net_pct, benchmark_pct):
    if net_pct is None or benchmark_pct is None:
        return None
    return {**RETURN_TARGET, "met": net_pct >= RETURN_TARGET["minimum_net_pct"]
            and net_pct - benchmark_pct >= RETURN_TARGET["minimum_excess_pp"]}


def strategies():
    return [{"id": "dual_volume_release", "name": "60F 双形态", "version": RELEASE, "timeframes": ["60F"],
             "allocation_revision": EXECUTION, "max_entry_risk_pct": MAX_ENTRY_RISK_PCT,
             "position_weight": CAMPAIGN_WEIGHT_LIMIT, "support_priority_pct": SUPPORT_PRIORITY_PCT,
             "family_max_entry_risk_pct": {f: family_risk_limit(MAX_ENTRY_RISK_PCT, f)
                                           for f in ("trend_pullback", "base_rebound")},
             "return_target": dict(CURRENT_TARGET)}]


def results(limit=50):
    return list_runs(limit, strategy_ids=REPORT_STRATEGIES)


def result(run_id, offset=0, limit=100):
    report = load_run(run_id, offset, limit)
    if not report or report["strategy_id"] not in REPORT_STRATEGIES:
        return None
    execution = report.get("execution_version")
    if execution in {"support-priority-20-1", "elastic-2-0", "elastic-2-0-pool"}:
        metrics, diagnostics = report["metrics"], report["diagnostics"]
        met = meets_current_target(
            metrics["total_return_pct"], diagnostics.get("benchmark_pct"),
            metrics["max_drawdown_pct"], diagnostics.get("hourly_drawdown_pct"),
        )
        return {**report, "current_target": {**CURRENT_TARGET, "met": met}}
    if execution in {"proportional-runner-1", "proportional-runner-risk8-1"}:
        net = report["metrics"]["total_return_pct"]
        diagnostics = report["diagnostics"]
        target = RUNNER_TARGET if execution == "proportional-runner-1" else RISK8_TARGET
        return {**report, "current_target": {**target, "met": (
            net >= target["minimum_net_pct"] and diagnostics["excess_pp"] >= target["minimum_excess_pp"]
            and max(report["metrics"]["max_drawdown_pct"], diagnostics["hourly_drawdown_pct"]) <= target["maximum_drawdown_pct"]
        )}}
    return {**report, "current_target": return_target(
        report.get("metrics", {}).get("total_return_pct"),
        report.get("diagnostics", {}).get("benchmark_pct"),
    )}
