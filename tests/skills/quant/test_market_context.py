from dataclasses import replace

import numpy as np
import pandas as pd

from skills.quant.market_context import MarketPolicy
from skills.quant.tranche_engine import simulate
from tests.skills.quant.test_tranches import fixture, config


def with_market(stock):
    n = len(stock.times)
    for k in [
        "market_entry_allowed",
        "market_add_allowed",
        "market_context_valid",
        "market_systemic_weak",
        "market_resilient",
    ]:
        stock.data[k] = np.ones(n, dtype=bool)
    stock.data["market_beta"] = np.ones(n)
    stock.data["market_excess_pct"] = np.ones(n)
    return stock


def test_market_entry_decision_uses_signal_day_not_execution_day():
    s, t = fixture([10, 10.1, 10.2, 10.3])
    with_market(s)
    s.data["market_entry_allowed"][0] = False
    r = simulate([s], t, "swing_60f_v8", config(), MarketPolicy())
    assert (
        not r["open_positions"] and r["execution_audit"]["market_entry_rejected"] == 1
    )
    s.data["market_entry_allowed"][0] = True
    s.data["market_entry_allowed"][1] = False
    r = simulate([s], t, "swing_60f_v8", config(), MarketPolicy())
    assert len(r["open_positions"]) == 1


def test_systemic_panic_never_defers_a_price_stop():
    s, t = fixture([10, 9.7, 9.6, 9.5])
    with_market(s)
    r = simulate(
        [s],
        t,
        "swing_60f_v8",
        config(),
        MarketPolicy(entry_mode="none", soft_grace_days=1),
    )
    assert r["trades"][0]["reason"] == "stop_loss"
    assert not r["trades"][0]["market_grace_used"]


def test_soft_exit_receives_only_one_observation_session():
    s, t = fixture([10, 9.95, 9.94, 9.93, 9.92, 9.91])
    with_market(s)
    s.signals[0]["stop"] = 9.7
    s.data["tranche_trend_failed"][1:] = True
    cfg = config()
    cfg = replace(
        cfg, base=replace(cfg.base, trend_exit=True, min_trend_holding_bars=1)
    )
    r = simulate(
        [s],
        t,
        "swing_60f_v8",
        cfg,
        MarketPolicy(entry_mode="none", guard_adds=False, soft_grace_days=1),
    )
    assert r["execution_audit"]["systemic_soft_grace"] == 1
    assert pd.Timestamp(r["trades"][0]["exit_time"]).normalize() == t[3].normalize()
    assert r["trades"][0]["buy_legs"] == 1


def test_invalid_index_context_cannot_grant_a_soft_exit_delay():
    s, t = fixture([10, 9.95, 9.94, 9.93])
    with_market(s)
    s.signals[0]["stop"] = 9.7
    s.data["tranche_trend_failed"][1:] = True
    s.data["market_context_valid"][1:] = False
    cfg = config()
    cfg = replace(
        cfg, base=replace(cfg.base, trend_exit=True, min_trend_holding_bars=1)
    )
    r = simulate(
        [s], t, "swing_60f_v8", cfg, MarketPolicy(entry_mode="none", soft_grace_days=1)
    )
    assert pd.Timestamp(r["trades"][0]["exit_time"]).normalize() == t[2].normalize()

