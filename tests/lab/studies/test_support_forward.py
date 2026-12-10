from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from lab.studies import support_forward as forward
from skills.quant.adaptive_policy import fixed_policy
from tests.skills.quant.test_tranches import fixture
from workflows.quant.features.v4_context import V4Context


def _input():
    stock, clock = fixture([10., 10.1])
    stock.signals[0]["evidence"] = {"opening_bid_mode": "uncapped"}
    for key in ("low", "high"):
        stock.data["swing_" + key] = np.repeat(stock.data[key][:, None], 8, axis=1)
    days = clock.normalize()
    policies = {d: replace(fixed_policy(), observed_date=str(d.date())) for d in days}
    prices = pd.DataFrame({k: stock.data[k] for k in ("open", "close", "scale", "up_limit", "down_limit")},
                          index=days)
    marks = {(stock.code, days[-1] + pd.Timedelta(minutes=m)): 10.1 for m in (630, 690, 840, 900)}
    return forward.ForwardData([stock], V4Context(clock, policies, frozenset()), {}, {},
                               {d: {stock.code} for d in days}, {stock.code: "主板"}, {stock.code: prices},
                               marks, {(stock.code, d): 1. for d in days}, {})


def test_forward_preserves_prior_high_water_mark_and_consumed_signals():
    data = _input()
    report = forward.replay(data, initial_cash=900_000, initial_peak=1_000_000)
    assert report["hourly"]["drawdown_pct"] == pytest.approx(10)
    assert report["hourly"]["peak_nav"] == 1_000_000
    assert report["ledger"]["fills"] == 1
    assert report["ledger"]["ending_nav"] == pytest.approx(report["metrics"]["ending_equity"])
    assert report["reservations"][0]["spent"] == 0
    position, = report["open_positions"]
    assert position["entry_time"] == "2026-01-06T09:30:00"
    consumed = {(position["ts_code"], position["family"], position["leg"])}
    flat = forward.replay(data, initial_cash=900_000, consumed=consumed)
    assert flat["metrics"]["ending_equity"] == 900_000
    assert flat["reservations"][-1]["orders"] == []
    reduced = forward.replay(data, initial_cash=900_000, policy_transform=lambda p: replace(p, risk_multiplier=.5))
    assert 0 < reduced["reservations"][1]["spent"] < report["reservations"][1]["spent"]
    with pytest.raises(ValueError, match="Historical peak"):
        forward.replay(data, initial_cash=900_000, initial_peak=800_000)
    with pytest.raises(ValueError, match="redate or reprice"):
        forward.replay(data, initial_cash=900_000, policy_transform=lambda p: replace(p, observed_date="2030-01-01"))


def test_forward_missing_position_mark_fails():
    data = _input()
    data.marks.pop(("600000.SH", pd.Timestamp("2026-01-06 11:30")))
    with pytest.raises(ValueError, match="Missing hourly"):
        forward.replay(data, initial_cash=900_000)


def test_late_or_reconstructed_close_cannot_generate_an_order(monkeypatch):
    run = dict(as_of="2026-11-27 15:00:00", version="60f-resonance-v1.6",
               created_at="2026-11-30 09:16:00+08:00", metadata={"reconstructed": True})
    monkeypatch.setattr(forward, "visible_close_snapshot", lambda *_: run)
    with pytest.raises(ValueError, match="timely"):
        forward._published("2026-11-27", "2026-11-30")
    run["created_at"] = "2026-11-29 09:00:00+08:00"
    with pytest.raises(ValueError, match="Invalid close"):
        forward._published("2026-11-27", "2026-11-30")
