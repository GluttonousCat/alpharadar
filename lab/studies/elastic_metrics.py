"""Daily participation in CSI 300 moves for a marked-to-market research account."""

from datetime import date
from math import isfinite
from numbers import Real

import numpy as np


def _returns(levels):
    if any(isinstance(x, bool) or not isinstance(x, Real) or not isfinite(x) or x <= 0 for x in levels):
        raise ValueError("Expected finite, positive account values and CSI 300 closes")
    values = np.asarray(levels, dtype=float)
    return np.diff(values) / values[:-1]


def elasticity(equity, closes):
    """Use the first close as the base. Include cash days and flat index days in OLS.

    Capture is the ratio of sums of daily simple returns on the specified index
    days. A negative downside capture means the account gained on those days.
    """
    dates = [row.get("date") for row in equity]
    if not dates or any(not isinstance(d, str) or date.fromisoformat(d).isoformat() != d
                        for d in (*dates, *closes)):
        raise ValueError("Expected a nonempty calendar of ISO dates")
    if dates != sorted(d for d in closes if dates[0] <= d <= dates[-1]):
        raise ValueError("Account dates must match every CSI 300 session once and in order")

    strategy = _returns([row.get("equity") for row in equity])
    benchmark = _returns([closes[d] for d in dates])
    up, down = benchmark > 0, benchmark < 0

    def capture(mask):
        if not mask.any():
            return None
        return float(100 * strategy[mask].sum() / benchmark[mask].sum())

    beta = None
    # Identical percentage changes can differ by a few ULPs after division.
    if benchmark.size > 1 and np.ptp(benchmark) > 4 * np.finfo(float).eps:
        x = benchmark - benchmark.mean()
        y = strategy - strategy.mean()
        beta = float((x @ y) / (x @ x))
    return dict(benchmark_up_days=int(up.sum()), benchmark_down_days=int(down.sum()),
                up_capture_pct=capture(up), down_capture_pct=capture(down),
                best_day_pct=float(100 * strategy.max()) if strategy.size else None,
                worst_day_pct=float(100 * strategy.min()) if strategy.size else None,
                beta=beta)
