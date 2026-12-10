from dataclasses import replace

import pandas as pd
import pytest

from lab.studies.support_sizing import continuous, variants
from lab.studies.v4_universe_search import _audit
from skills.quant.adaptive_policy import fixed_policy


def test_forward_reconciliation_uses_starting_balance_from_the_actual_account():
    report = dict(config={"base": {"initial_cash": 1_100_000}},
                  metrics=dict(realized_pnl=30, ending_equity=1_100_035),
                  trades=[], open_positions=[dict(unrealized_pnl=5, fills=[])])
    _audit(report)
    report["metrics"]["ending_equity"] -= 1
    with pytest.raises(ValueError, match="reconcile"):
        _audit(report)


def test_entry_variants_preserve_suspension_and_risk_caps():
    full = replace(fixed_policy(), state="full")
    balanced = replace(full, state="balanced", risk_multiplier=.7, entry_weights=(.4, .4, .2))
    paused = replace(balanced, risk_multiplier=0., allow_add=False)
    candidates = dict(variants())
    assert candidates["532"](full) == full
    assert candidates["532"](balanced) == balanced
    assert candidates["622_half"](full) == replace(full, entry_weights=(.6, .2, .2))
    assert candidates["622_half"](balanced) == replace(balanced, risk_multiplier=.35)
    assert candidates["721_half"](full) == replace(full, entry_weights=(.7, .2, .1))
    assert candidates["721_half"](balanced) == replace(balanced, risk_multiplier=.35)
    for transform in candidates.values():
        assert transform(paused) == paused
        assert transform(full).max_entry_risk_pct == full.max_entry_risk_pct
        assert transform(full).exposure_cap == full.exposure_cap


def test_continuous_account_counts_each_day_once_and_keeps_the_initial_benchmark():
    dates = ["2026-11-20", "2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26"]
    market = pd.DataFrame(dict(ts_code="000300.SH", trade_date=dates[:2], close=[100., 90.]))
    history = dict(config={"base": dict(initial_cash=100., slippage=.0005)}, open_positions=[], trades=[],
                   equity=[dict(date=dates[0], equity=100., exposure=0.),
                           dict(date=dates[1], cash=111., equity=111., positions=0, exposure=0.)],
                   metrics=dict(total_return_pct=11., total_fees=1.))
    hourly = dict(stale_position_marks=0, drawdown_pct=1.)
    bridge = {dates[1]: 90., dates[2]: 93., dates[3]: 92.}
    tail = dict(config={"base": dict(initial_cash=111.)}, trades=[], open_positions=[],
                equity=[dict(date=dates[3], equity=111., positions=0, exposure=0.),
                        dict(date=dates[4], equity=110., exposure=0.)],
                csi300_closes={dates[3]: 92., dates[4]: 94.}, hourly=dict(hourly, drawdown_pct=3.),
                metrics=dict(total_fees=.5, total_return_pct=100 * (110 / 111 - 1)))
    result = continuous(history, hourly, bridge, tail, market)
    assert result["sessions"] == 5
    assert result["net_pct"] == pytest.approx(10)
    assert result["excess_pp"] == pytest.approx(16)
    assert result["daily_drawdown_pct"] == pytest.approx(100 / 111)
    assert result["hourly_drawdown_pct"] == 3
    assert result["fees"] == 1.5 and result["met"]
    marked = continuous(history, hourly, bridge, dict(tail, open_positions=[dict(unrealized_pnl=1.)]), market)
    assert marked["realized_pct"] == pytest.approx(9)
    with pytest.raises(ValueError, match="boundary"):
        continuous(history, hourly, bridge, dict(tail, config={"base": {"initial_cash": 100.}}), market)
    with pytest.raises(ValueError, match="boundary"):
        continuous(dict(history, open_positions=[{}]), hourly, bridge, tail, market)
    with pytest.raises(ValueError, match="calendar"):
        continuous(history, hourly, bridge, dict(tail, equity=tail["equity"][:1]), market)
