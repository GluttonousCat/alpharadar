import pytest

from lab.studies.elastic_metrics import elasticity


def _account(*values):
    return [dict(date=f"2026-01-{i:02d}", equity=value) for i, value in enumerate(values, 5)]


def test_capture_uses_sums_including_cash_days_and_beta_includes_flat_index_days():
    # Index +10%, -10%, flat, +20%. Account +5%, +4%, -4%, then flat in cash.
    equity = _account(100, 105, 109.2, 104.832, 104.832)
    equity[-1]["positions"] = 0
    closes = {"2026-01-09": 118.8, "2026-01-05": 100, "2026-01-06": 110,
              "2026-01-08": 99, "2025-12-31": 90, "2026-01-07": 99}
    assert elasticity(equity, closes) == pytest.approx(dict(
        benchmark_up_days=2, benchmark_down_days=1, up_capture_pct=100 * 5 / 30,
        down_capture_pct=-40, best_day_pct=5, worst_day_pct=-4, beta=-.03))


def test_constant_market_return_and_empty_subsets_are_undefined():
    closes = {"2026-01-05": 100, "2026-01-06": 101, "2026-01-07": 102.01}
    result = elasticity(_account(100, 100, 100), closes)
    assert result["up_capture_pct"] == 0
    assert result["down_capture_pct"] is result["beta"] is None
    single = elasticity(_account(100), closes)
    assert single["benchmark_up_days"] == single["benchmark_down_days"] == 0
    assert single["up_capture_pct"] is single["down_capture_pct"] is None
    assert single["best_day_pct"] is single["worst_day_pct"] is single["beta"] is None


def test_rejects_missing_duplicate_reversed_and_malformed_sessions():
    a, b, c = _account(100, 101, 102)
    closes = {"2026-01-05": 20, "2026-01-06": 22, "2026-01-07": 21}
    for rows in ([], [a, c], [a, b, b, c], [a, c, b], [c, b, a], [dict(a, date="20260105")]):
        with pytest.raises(ValueError):
            elasticity(rows, closes)
    del closes[b["date"]]
    with pytest.raises(ValueError):
        elasticity([a, b, c], closes)


@pytest.mark.parametrize("bad", [None, 0, -1, float("nan"), float("inf"), True])
def test_rejects_invalid_levels_in_either_series(bad):
    closes = {"2026-01-05": 100, "2026-01-06": 110}
    with pytest.raises(ValueError):
        elasticity(_account(bad, 110), closes)
    closes["2026-01-06"] = bad
    with pytest.raises(ValueError):
        elasticity(_account(100, 110), closes)
