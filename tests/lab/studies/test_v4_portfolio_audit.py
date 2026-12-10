from copy import deepcopy
from dataclasses import replace

import pandas as pd
import pytest

from skills.quant.adaptive_policy import fixed_policy
from lab.quant.adaptive_tranches import simulate_adaptive
from tests.skills.quant.test_tranches import config, fixture
from workflows.quant.features.v4_context import V4Context
from skills.quant.exit_windows import exit_terms
from lab.studies.v4_portfolio_audit import audit_ledger


@pytest.mark.parametrize(("family", "stop", "v15_fills", "wide_fills"), [
    ("base_rebound", 9.3, True, True), ("base_rebound", 9.2, True, True),
    ("base_rebound", 9.0, False, True), ("base_rebound", 8.99, False, False),
    ("trend_pullback", 9.5, True, True), ("trend_pullback", 9.499, False, True),
    ("trend_pullback", 9.4, False, True), ("trend_pullback", 9.399, False, False),
])
def test_new_full_market_distance_changes_fill_without_raising_cash_at_risk(family, stop, v15_fills, wide_fills):
    stock, clock = fixture([10., 10., 10.1, 10.2, 10.3, 10.4])
    stock.signals[0]["stop"] = stop
    stock.signals[0]["family"] = family
    policy = replace(fixed_policy(), state="full", regime="trend_up")
    ctx = V4Context(clock, dict.fromkeys(clock.normalize(), policy), frozenset())
    for cap, filled in ((None, False), (8, v15_fills), (10, wide_fills)):
        current, plan = exit_terms(ctx, "keep_tail", config(), max_entry_risk_pct=cap)
        report = simulate_adaptive([stock], clock, current.policies, plan)
        positions = report["trades"] + report["open_positions"]
        assert bool(positions) == filled
        if not positions:
            continue
        buy = positions[0]["fills"][0]
        assert 0 < buy["inventory_risk"] <= buy["risk_limit"] <= 3_500
        fields = ("open", "close", "up_limit", "down_limit", "scale")
        prices = {stock.code: pd.DataFrame({k: stock.data[k] for k in fields}, index=clock.normalize())}
        receipt = audit_ledger(report, prices, {stock.code: "主板"})
        assert receipt["entry_risk_by_family"][family]["above_four_pct"] >= 1
        report["equity"][0]["decision_policy"]["max_entry_risk_pct"] = 4
        with pytest.raises(ValueError, match="risk budget"):
            audit_ledger(report, prices, {stock.code: "主板"})


def test_new_global_distance_preserves_tighter_regime_limits_and_risk_budgets():
    clock = pd.bdate_range("2026-01-05", periods=5)
    old = {day: replace(fixed_policy(), state=state, max_entry_risk_pct=cap)
           for day, (state, cap) in zip(clock, [("full", 4), ("balanced", 3.5),
                                                ("defensive", 3), ("halt", 3), ("full", 2)], strict=True)}
    ctx = V4Context(clock, old, frozenset())
    current, plan = exit_terms(ctx, "keep_tail", config(), max_entry_risk_pct=8)
    assert [p.max_entry_risk_pct for p in current.policies.values()] == [8, 3.5, 3, 3, 2]
    assert [p.max_entry_risk_pct for p in old.values()] == [4, 3.5, 3, 3, 2]
    assert (plan.base.max_entry_risk_pct, plan.base.risk_budget_pct) == (8, .35)


def _ledger(stock, clock):
    plan = config()
    report = simulate_adaptive(
        [stock], clock, dict.fromkeys(clock.normalize(), fixed_policy()), plan
    )
    fields = ("open", "close", "up_limit", "down_limit", "scale")
    prices = {
        stock.code: pd.DataFrame(
            {k: stock.data[k] for k in fields}, index=clock.normalize()
        )
    }
    boards = {stock.code: "mainboard"}
    return report, prices, boards


@pytest.fixture
def ledger_data():
    return _ledger(*fixture([10, 10.1, 10.2, 10.6, 10.9, 11.1, 11.2, 11, 10.9, 10.8, 10.7]))


def test_style_follows_each_campaign_through_additions_and_partial_sales():
    stock, clock = fixture([10, 10.1, 10.2, 10.6, 10.9, 11.1, 11.2, 11, 10.9, 10.8,
                            10, 10.1, 10.2, 10.6, 10.9, 11.1])
    stock.signals[0]["evidence"] = {"style": "第一轮"}
    stock.signals.append(dict(stock.signals[0], i=10, leg=clock[10].isoformat(), evidence={"style": "第二轮"}))
    report, prices, boards = _ledger(stock, clock)
    assert len(report["trades"][0]["fills"]) == 6
    assert len(report["open_positions"][0]["fills"]) == 5
    receipt = audit_ledger(report, prices, boards)
    values = [r["equity"] - r["cash"] for r in report["equity"]]
    assert receipt["style_values"] == pytest.approx({"第一轮": sum(values[:10]), "第二轮": sum(values[10:])})
    assert receipt["boards"]["mainboard"]["closing_value_sum"] == pytest.approx(sum(values))


@pytest.mark.parametrize("entry", [None, {}, {"style": "  "}, {"style": 1}])
def test_missing_style_preserves_unclassified_position_value(ledger_data, entry):
    report, prices, boards = ledger_data
    report["trades"][0]["entry_evidence"] = entry
    receipt = audit_ledger(report, prices, boards)
    assert receipt["style_values"] == {"未分类": receipt["boards"]["mainboard"]["closing_value_sum"]}


def test_cash_and_marks_rebuild_from_the_raw_quote_tape(ledger_data):
    report, prices, boards = ledger_data
    result = audit_ledger(report, prices, boards)
    assert result["boards"]["mainboard"]["closing_value_sum"] == pytest.approx(
        sum(r["equity"] - r["cash"] for r in report["equity"])
    )
    assert (
        result["fills"]
        == report["metrics"]["buy_fills"] + report["metrics"]["sell_fills"]
    )
    assert result["verified_net_pct"] == pytest.approx(
        report["metrics"]["total_return_pct"]
    )
    assert result["max_cash_or_nav_error"] < 0.01
    changed = deepcopy(report)
    changed["trades"][0]["fills"][0]["fee"] += 1
    with pytest.raises(ValueError, match="fee discrepancy"):
        audit_ledger(changed, prices, boards)


@pytest.mark.parametrize("field", ["close", "scale"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), 0.0, -1.0])
def test_invalid_held_quote_cannot_pass_as_a_suspension(ledger_data, field, value):
    report, prices, boards = ledger_data
    quotes = next(iter(prices.values()))
    quotes.loc[pd.Timestamp("2026-01-13"), field] = value
    with pytest.raises(ValueError, match="Invalid closing quote.*2026-01-13"):
        audit_ledger(report, prices, boards)


def test_missing_bar_carries_forward_the_previous_mark(ledger_data):
    report, prices, boards = ledger_data
    quotes = next(iter(prices.values()))
    quotes.drop(pd.Timestamp("2026-01-13"), inplace=True)
    previous, suspended = report["equity"][5:7]
    assert suspended["date"] == "2026-01-13"
    suspended["equity"] = previous["equity"]
    receipt = audit_ledger(report, prices, boards)
    assert receipt["boards"]["mainboard"]["closing_value_sum"] == pytest.approx(
        sum(r["equity"] - r["cash"] for r in report["equity"])
    )


def test_invalid_scale_rejected_before_converting_fill_quantity(ledger_data):
    report, prices, boards = ledger_data
    quotes = next(iter(prices.values()))
    quotes.loc[pd.Timestamp("2026-01-06"), "scale"] = 0
    with pytest.raises(ValueError, match="Invalid execution scale.*2026-01-06"):
        audit_ledger(report, prices, boards)


def test_finite_quote_can_overflow_the_closing_value(ledger_data):
    report, prices, boards = ledger_data
    quotes = next(iter(prices.values()))
    quotes.loc[pd.Timestamp("2026-01-13"), "close"] = 1e308
    with pytest.raises(ValueError, match="Invalid closing value.*2026-01-13"):
        audit_ledger(report, prices, boards)


@pytest.mark.parametrize("field", ["equity", "cash"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), None])
def test_daily_cash_and_equity_require_finite_values(ledger_data, field, value):
    report, prices, boards = ledger_data
    report["equity"][1][field] = value
    with pytest.raises(ValueError, match="Non-finite cash or valuation.*2026-01-06"):
        audit_ledger(report, prices, boards)
