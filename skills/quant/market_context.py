"""Causal index regimes and lagged market-relative evidence, never trade signals.

Two independent index series must have complete native sessions. Index daily
context is explicitly aggregated from completed 60F closes, without filling any
missing bar. Stock entry shapes remain exclusively 60F.
"""

from dataclasses import dataclass


VERSION = "dual-index-context-v11"
MODES = ("any_fast", "any_trend", "both_trend", "avoid_both_down", "daily_trend")


@dataclass(frozen=True)
class MarketPolicy:
    entry_mode: str = "any_trend"
    guard_adds: bool = True
    relative_filter: bool = False
    soft_grace_days: int = 0

    def __post_init__(self):
        if self.entry_mode not in ("none", *MODES):
            raise ValueError("未知指数状态门槛")
        if type(self.guard_adds) is not bool or type(self.relative_filter) is not bool:
            raise ValueError("指数开关必须为布尔值")
        if type(self.soft_grace_days) is not int or self.soft_grace_days not in (0, 1):
            raise ValueError("系统性回撤观察只允许0或1个交易日")

