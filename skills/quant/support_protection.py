"""Confirmed native-60F higher lows for opt-in after-close risk reduction."""

from dataclasses import dataclass
import math

import pandas as pd


@dataclass(frozen=True)
class SupportProtection:
    after_r: float = 0.5
    buffer_atr: float = 0.5

    def __post_init__(self):
        if (
            not math.isfinite(self.after_r)
            or not 0.5 <= self.after_r <= 2
            or not math.isfinite(self.buffer_atr)
            or not 0 <= self.buffer_atr <= 1
        ):
            raise ValueError("支撑保护启用进度须在0.5至2R、缓冲须在0至1ATR之间")


def protected_stop(position, close, atr, support, origin, known, decision, ready, cfg):
    stop = position["stop"]
    if (
        not ready
        or not all(math.isfinite(v) for v in (close, atr, support))
        or atr <= 0
        or origin <= pd.Timestamp(position["entry_time"]).value
        or known > pd.Timestamp(decision).value
        or known < origin
        or close - position["first_price"] + 1e-8 * atr
        < cfg.after_r * position["initial_risk"]
    ):
        return stop
    return max(stop, min(support - cfg.buffer_atr * atr, close - 0.1 * atr))
