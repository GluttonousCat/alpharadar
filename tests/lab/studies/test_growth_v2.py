import pandas as pd
import pytest

from lab.studies import growth_v2, growth_watch
from skills.quant.adaptive_policy import fixed_policy
from skills.quant.growth import GrowthScreen, eligible
from skills.quant.prepare import MarketSeries
from skills.trend.resonance import benchmark_for
from tools.market.universe import board_of, strategy_member


def _row(end="2025-12-31", announced="2026-03-20", code="300001.SZ", sales=8., profit=10., yoy=-5.):
    return dict(ts_code=code, end_date=pd.Timestamp(end), ann_date=pd.Timestamp(announced),
                revenue_yoy_pct=sales, net_profit=profit, profit_yoy_pct=yoy)


def test_growth_uses_latest_period_known_before_signal_day_without_falling_back():
    screen = GrowthScreen(pd.DataFrame([
        _row("2026-03-31", "2026-04-20", sales=0),
        _row("2025-09-30", "2026-04-14", sales=80),
        _row(),
    ]))
    assert screen.evidence("300001.SZ", "2026-03-20 15:00") is None
    assert screen.evidence("300001.SZ", "2026-04-20 15:00")["revenue_yoy_pct"] == 8
    assert screen.evidence("300001.SZ", "2026-04-21") is None


@pytest.mark.parametrize("change", [
    {"sales": -1}, {"profit": 0}, {"sales": float("nan")}, {"profit": float("inf")},
])
def test_growth_rejects_invalid_fundamentals(change):
    row = _row(**change)
    screen = GrowthScreen(pd.DataFrame([row]))
    assert screen.evidence(row["ts_code"], "2026-04-20") is None


def test_growth_does_not_require_a_positive_prior_profit_but_rejects_stale_data():
    screen = GrowthScreen(pd.DataFrame([_row(code="688001.SH", yoy=None)]))
    assert screen.evidence("688001.SH", "2026-04-21")["profit_yoy_pct"] is None
    assert screen.evidence("688001.SH", "2026-08-04") is None


@pytest.mark.parametrize("sector", ["银行", "股份制银行Ⅱ", "国有大型银行Ⅱ", "城商行Ⅱ", "农商行Ⅱ"])
def test_bank_preference_is_separate_from_exchange_access(sector):
    proof = {"resonance": {"sector": sector}}
    assert eligible("600000.SH", proof, "pool")
    assert not eligible("600000.SH", proof, "all")
    assert eligible("600000.SH", proof, "main", skip_banks=False)
    assert not eligible("688001.SH", proof, "main", skip_banks=False)
    assert not eligible("920001.BJ", proof, "all", skip_banks=False)
    with pytest.raises(ValueError):
        eligible("600000.SH", proof, "unknown")


def test_pool_accepts_new_chinext_prefix_and_does_not_require_a_sector_for_access():
    code = "302132.SZ"
    assert board_of(code) == "创业板"
    assert benchmark_for(code) == "399006.SZ"
    assert strategy_member(dict(ts_code=code, name="测试股份"))
    assert eligible(code, {}, "pool")
    assert eligible("920001.BJ", {}, "pool")
    assert not eligible("999999.XX", {}, "pool")


def test_pool_checks_dated_names_before_ranking_and_detects_stale_membership():
    members = [dict(ts_code=c, name="普通股份") for c in ("920001.BJ", "302132.SZ", "600000.SH")]
    names = pd.DataFrame([dict(m, start_date="20260101", end_date=None) for m in members])
    names.loc[2, "name"] = "*ST示例"
    clock = pd.DatetimeIndex(["2026-01-05 15:00"])
    observed = {clock[0].normalize(): {"302132.SZ", "920001.BJ"}}
    growth_v2.verify_membership(members, names, observed, clock)
    observed[clock[0].normalize()].remove("302132.SZ")
    with pytest.raises(ValueError, match="rebuild"):
        growth_v2.verify_membership(members, names, observed, clock)


def test_permissions_precede_ranking_and_growth_is_a_preference_not_a_hard_filter():
    screen = GrowthScreen(pd.DataFrame([_row()]))
    def stock(code, sector, score, amount=None):
        signal = dict(i=0, score=score, evidence={"prior_close_bid": 9, "resonance": {"sector": sector},
                                                 "prior_amount20": amount})
        return MarketSeries(code, code, pd.NaT, pd.DatetimeIndex(["2026-04-21"]), {}, [signal])
    stocks = [stock("300001.SZ", "电力设备", -5), stock("688001.SH", "半导体", -2),
              stock("600000.SH", "股份制银行Ⅱ", 0), stock("600900.SH", "电力", -1),
              stock("601318.SH", "保险Ⅱ", -3, 5e7), stock("600030.SH", "证券Ⅱ", -4, 1e8)]
    assert growth_v2.select(stocks, screen, "721_half") is stocks
    main = growth_v2.select(stocks, screen, "main")
    assert {s.code: s.signals[0]["score"] for s in main} == {"600900.SH": -2, "601318.SH": 0, "600030.SH": -1}
    group = growth_v2.select(stocks, screen, "all")
    assert {s.code for s in group} == {s.code for s in stocks} - {"600000.SH"}
    proof = group[0].signals[0]
    assert proof["score"] == 0 and proof["evidence"]["prior_close_bid"] == 9
    assert proof["evidence"]["growth"]["ann_date"] == "2026-03-20"
    assert "growth" not in stocks[0].signals[0]["evidence"]
    assert stocks[0].signals[0]["score"] == -5
    assert group[1].signals[0]["evidence"]["growth"] is None
    full = growth_v2.select(stocks, screen, "pool")
    assert {s.code for s in full} == {s.code for s in stocks}
    assert full[0].signals[0]["score"] == 0
    neutral = growth_v2.select(stocks, screen, "pool_neutral")
    assert neutral[0].signals[0]["score"] < 0


def test_exposure_aggregates_daily_values_before_dividing_and_reconciles_cash():
    equity = [dict(equity=100., cash=40.), dict(equity=105., cash=85.)]
    history = {"boards": {"创业板": {"closing_value_sum": 60.}}, "style_values": {"成长": 60.}}
    tail = {"boards": {"科创板": {"closing_value_sum": 20.}}, "style_values": {"成长": 20.}}
    assert growth_v2.exposure(equity, history, tail) == ({"创业板": 75., "科创板": 25.}, {"成长": 100.})
    with pytest.raises(ValueError, match="Board or style"):
        growth_v2.exposure(equity, history)


def test_verify_account_compares_target_access_fills_and_cash():
    trade = dict(ts_code="600900.SH", entry_evidence={"resonance": {"sector": "电力"}})
    report = dict(run_id="run", trades=[trade], open_positions=[dict(trade, unrealized_pnl=1)],
                  config={"base": {"initial_cash": 100}},
                  metrics=dict(total_return_pct=10., max_drawdown_pct=1., ending_equity=110., realized_pnl=9.),
                  diagnostics=dict(benchmark_pct=-6., hourly_drawdown_pct=2., access_mode="main",
                                   board_exposure_pct={"主板": 100.}, target_met=True))
    growth_v2.verify_account(report, "main")
    for change in (dict(benchmark_pct=-5.), dict(board_exposure_pct={"创业板": 100.}), dict(hourly_drawdown_pct=4.)):
        with pytest.raises(ValueError, match="verification"):
            growth_v2.verify_account(dict(report, diagnostics={**report["diagnostics"], **change}), "main")
    with pytest.raises(ValueError, match="verification"):
        growth_v2.verify_account(dict(report, open_positions=[]), "main")
    with pytest.raises(ValueError, match="verification"):
        growth_v2.verify_account(dict(report, trades=[dict(trade, ts_code="301001.SZ")]), "main")


def test_preview_uses_the_same_access_growth_and_ordering_without_changing_the_close(monkeypatch):
    def row(code, sector, rank):
        return dict(ts_code=code, name=code, pattern="trend_pullback", opportunity_rank=rank,
                    evidence={"resonance": {"sector": sector}})

    orders = [row("600000.SH", "股份制银行Ⅱ", 1), row("600900.SH", "电力", 2), row("300001.SZ", "设备", 3)]
    orders += [dict(row("600111.SH", "化工", 4), name="*ST示例"), dict(row("600222.SH", "电力", 5), name="示例退")]
    def close(day, following):
        assert day == "2026-04-21" and following == "2026-04-22"
        return fixed_policy(), orders, set(), {"eligible": 3}

    monkeypatch.setattr(growth_watch, "_published", close)
    monkeypatch.setattr(growth_watch, "growth_disclosures", lambda *_: pd.DataFrame([_row()]))
    result = growth_watch.preview("2026-04-21")
    assert "queues" not in result
    assert [r["ts_code"] for r in result["queue"]] == ["300001.SZ", "600000.SH", "600900.SH"]
    assert result["queue"][0]["growth"]["ann_date"] == "2026-03-20"
    assert "growth" not in orders[2]["evidence"]
