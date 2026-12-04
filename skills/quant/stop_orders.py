"""Preplaced protective stops, resolved conservatively on native raw 60F bars.

This is an explicit execution scenario, not a fill at a hindsight daily low.
Stops are fixed before the session. Intrabar touch fills are approximations;
gap opens, price limits, volume caps and lot settlement still apply.
"""

from dataclasses import dataclass
import math

import pandas as pd


@dataclass(frozen=True)
class StopBar:
    end: pd.Timestamp
    open: float
    low: float
    volume: float
    resolution: str = "60F"
    close: float = float("nan")


@dataclass(frozen=True)
class IntradayProtection:
    after_r: float = 1
    minimum_profit_pct: float = 1

    def __post_init__(self):
        if not (
            math.isfinite(self.after_r)
            and 0.5 <= self.after_r <= 2
            and math.isfinite(self.minimum_profit_pct)
            and 0.5 <= self.minimum_profit_pct <= 3
        ):
            raise ValueError("盘中保本保护须在0.5至2R、0.5至3%浮盈后启用")


def completed_bar_protection(position, close, cost_floor, policy):
    if not math.isfinite(close) or close <= 0:
        raise ValueError("盘中保护缺少原生完成K线收盘价")
    progress = close - position["first_price"]
    eps = 1e-10 * close
    if (
        progress + eps < policy.after_r * position["initial_risk"]
        or progress / position["first_price"] * 100 + 1e-8 < policy.minimum_profit_pct
    ):
        return position["stop"]
    return max(position["stop"], min(cost_floor, close - eps))


def stop_reference(bar, raw_stop, activated=False):
    if not math.isfinite(raw_stop) or raw_stop <= 0:
        raise ValueError("保护止损价必须为有限正数")
    if activated:
        return bar.open
    if bar.open <= raw_stop:
        return bar.open
    return raw_stop if bar.low <= raw_stop else None
