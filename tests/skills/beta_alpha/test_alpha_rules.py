"""alpha four-quadrant rule tests (pure functions, no DB)"""
from __future__ import annotations

from skills.beta_alpha.skills.alpha import classify_drift, edge_trend, to_yuan
from skills.beta_alpha.analysis.alpha_context import forecast_divergence


def test_to_yuan_unit_factors():
    assert to_yuan(1.5, "亿元") == 1.5e8
    assert to_yuan(2, "万元") == 2e4
    assert to_yuan(3, "百万元") == 3e6
    assert to_yuan(0.4, "万亿元") == 4e11
    # growth rates / multiples are not converted
    assert to_yuan(25.0, "%") == 25.0
    assert to_yuan(1.2, "倍") == 1.2
    # unknown/empty unit passes through unchanged (conservative)
    assert to_yuan(7, None) == 7.0
    assert to_yuan(7, "火星币") == 7.0


def test_to_yuan_strips_whitespace():
    assert to_yuan(1.0, " 亿元 ") == 1e8


def test_divergence_compares_scaled_rmb_separately_from_foreign_currency():
    rows = [
        {"report_id": report_id, "forecast_type": "revenue", "forecast_period": "2027", "org_name": org,
         "forecast_unit": unit, "forecast_value": value}
        for report_id, org, unit, value in [
            (1, "A", "亿元", 1), (2, "B", "万元", 10_000), (1, "A", "百万元", 999),
            (3, "C", "百万美元", 300), (4, "D", "亿美元", 4), (5, "C", "十亿美元", 0.5),
            (6, "A", "亿港元", 3), (7, "D", "港元", 5e8),
        ]
    ]
    stats = {s["unit"]: s for s in forecast_divergence(rows)}
    assert set(stats) == {"元", "美元", "港元"}
    assert stats["元"]["mean"] == 1e8 and stats["元"]["cv"] == 0 and stats["元"]["n_forecasts"] == 2
    assert stats["美元"]["mean"] == 4e8 and stats["美元"]["n_forecasts"] == 3 and stats["美元"]["n_orgs"] == 2
    assert stats["港元"]["mean"] == 4e8 and stats["港元"]["n_forecasts"] == 2


def test_divergence_keeps_unknown_legacy_ratio_units_in_their_own_groups():
    rows = [
        {"forecast_type": "roe", "forecast_period": "2027E", "org_name": org,
         "forecast_unit": unit, "forecast_value": value}
        for unit, value in [("%", 6), ("%同比", 10), ("% CAGR", 20), ("点", 30)]
        for org in ("甲", "乙")
    ]
    stats = {s["unit"]: (s["mean"], s["n_forecasts"]) for s in forecast_divergence(rows)}
    assert stats == {"%": (6, 2), "%同比": (10, 2), "% CAGR": (20, 2), "点": (30, 2)}


def test_classify_drift_direction():
    assert classify_drift(100, 110) == "上修"     # +10%
    assert classify_drift(100, 88) == "下修"      # -12%
    assert classify_drift(100, 101.5) == "持平"   # +1.5% < 3
    assert classify_drift(100, 98.5) == "持平"
    # negative base (loss narrowing/widening) uses the absolute value as denominator
    assert classify_drift(-100, -80) == "上修"    # loss narrowed 20%
    assert classify_drift(-100, -120) == "下修"   # loss widened


def test_classify_drift_insufficient_data():
    assert classify_drift(None, 100) is None
    assert classify_drift(100, None) is None
    assert classify_drift(0, 100) is None


def test_edge_trend_high_level_context():
    # marginal slowdown at a high growth level -> "高位降速" instead of a bare
    # "降速" (avoids misreading)
    assert edge_trend(182.49, 192.12) == "高位降速"
    assert edge_trend(262.28, 241.70) == "高位提速"
    assert edge_trend(60.0, 60.0) == "高位平稳"


def test_edge_trend_directions():
    assert edge_trend(20.0, 10.0) == "提速"
    assert edge_trend(10.0, 20.0) == "降速"
    assert edge_trend(12.0, 10.0) == "平稳"   # +2pp < 5pp


def test_edge_trend_negative_growth():
    assert edge_trend(-5.0, -20.0) == "负增收窄"
    assert edge_trend(-30.0, -10.0) == "负增扩大"
    assert edge_trend(-11.0, -10.0) == "负增持平"


def test_edge_trend_missing():
    assert edge_trend(None, 10.0) is None
    assert edge_trend(10.0, None) is None
